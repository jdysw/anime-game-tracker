import re
from datetime import datetime, timedelta

from sqlalchemy import and_, or_, select

from apps.api.calendar_visibility import activity_type
from apps.api.game_identity import MULTI_GAME_SOURCES, actual_game_name
from apps.api.models import Announcement, AnnouncementRevision, Event, Source


def game_event_rows(db, source, revision, *criteria):
    game = actual_game_name(source, revision)
    if game is None:
        return []
    query = select(Event, Source, AnnouncementRevision).join(
        AnnouncementRevision, Event.evidence_id == AnnouncementRevision.id,
    ).join(Announcement, AnnouncementRevision.announcement_id == Announcement.id).join(Source).where(
        or_(Source.game == game, Source.key.in_(MULTI_GAME_SOURCES)),
        Source.region == source.region, Event.active.is_(True), *criteria,
    )
    return [row for row in db.execute(query.order_by(Event.id))
            if actual_game_name(row[1], row[2]) == game]


def possible_duplicates(db, source, revision, kind, day, clock, *, limit=10, title=None, excerpt=""):
    criteria = [Event.kind == kind, Event.starts_on == day]
    if clock:
        criteria.append(or_(Event.starts_at.is_(None), Event.starts_at == clock))
    rows = game_event_rows(db, source, revision, *criteria)
    if kind == "activity" and title is not None:
        game = actual_game_name(source, revision) or source.game
        target_type = activity_type(game, title, excerpt)
        rows = [
            row for row in rows
            if activity_type(game, row[0].title, row[0].evidence_excerpt or "") == target_type
        ]
    return [row[0] for row in rows[:limit]]


def same_schedule(event, proposal):
    if event.starts_on != proposal.start.day:
        return False
    fields = [(event.starts_at, proposal.start.clock)]
    if proposal.end:
        fields.extend([(event.ends_on, proposal.end.day), (event.ends_at, proposal.end.clock)])
    return all(before is None or after is None or before == after for before, after in fields)


R1999_SOURCES = {"re1999-cn", "re1999-cn-weibo", "re1999-cn-bili", "gacha-core-cn"}
BRACKETED = re.compile(r"^[「【『]([^」】』]+)[」】』](.*)$")
LEAD_BRACKETED = re.compile(r"^[「【『\[]([^」】』\]]{2,40})[」】』\]]")
ACTIVITY_PREFIX = re.compile(r"^(?:限时活动|活动预告|活动说明)[：:\s]*")
ACTIVITY_SUFFIX = re.compile(r"\s*(?:活动)?(?:即将开始|即将开启|现已开启|限时开启|时间调整公告).*$")
BANNER_TRAILING_PROMO = re.compile(r"(?:即将开启|现已开启|限时开启).*$")
R1999_TIME_CHANGE = re.compile(r"(?:活动|征集)时间(?:调整为|延期至)[：:]?\s*([^\n。]+)")
ORIGINAL_WINDOW = re.compile(
    r"原定(?:活动时间|征集时间|时间)?[：:]?\s*"
    r"(\d{4}年\d{1,2}月\d{1,2}日\s*\d{1,2}:\d{2})\s*[~～至—-]\s*"
    r"(\d{4}年\d{1,2}月\d{1,2}日\s*\d{1,2}:\d{2})"
)


def bracketed_lead_name(title: str) -> str | None:
    match = LEAD_BRACKETED.match((title or "").strip())
    if not match:
        return None
    name = match.group(1).strip()
    if re.fullmatch(r"\d+\.\d+\s*版本", name):
        return None
    return name


def r1999_priority(source, revision):
    if source.key in {"re1999-cn", "re1999-cn-weibo"}:
        return 3 if R1999_TIME_CHANGE.search(revision.body) else 2
    if source.key == "re1999-cn-bili":
        return 1
    if any(line.startswith(("官方游戏内公告 #", "官方 TapTap 公告："))
           for line in revision.body.splitlines()):
        return 1
    return 0


def _r1999_identity(title, revision, excerpt=""):
    kind = activity_type("重返未来：1999", title, excerpt)
    signup = "签到" in title or "活动分类：签到活动" in revision.body.splitlines()
    name = title.removeprefix("限定卡池 · ")
    if kind == "banner":
        name = re.split(r"\s+·\s+", name, maxsplit=1)[0] if not name.startswith("轮换征集更新 · ") else name
    name = ACTIVITY_PREFIX.sub("", name).strip()
    name = ACTIVITY_SUFFIX.sub("", name).strip()
    if match := BRACKETED.fullmatch(name):
        label, suffix = match.groups()
        suffix = suffix.strip()
        if kind == "banner":
            suffix = BANNER_TRAILING_PROMO.sub("", suffix).strip()
        if (not suffix or signup and suffix in {"签到活动", "签到奖励活动"}
                or kind == "banner" and suffix in {"征集", "限时征集", "角色征集", "活动征集", "轮换征集", "常驻征集"}):
            name = label.strip()
    return kind, signup, name


def _cited_original_window(revision):
    if not R1999_TIME_CHANGE.search(revision.body):
        return None
    originals = set(ORIGINAL_WINDOW.findall(revision.body))
    if len(originals) != 1:
        return None
    try:
        return tuple(datetime.strptime(value.replace(" ", ""), "%Y年%m月%d日%H:%M")
                     for value in originals.pop())
    except ValueError:
        return None


def _schedule_window(start_day, start_clock, end_day, end_clock):
    if not (start_clock and end_day and end_clock):
        return None
    return (datetime.fromisoformat(f"{start_day}T{start_clock}"),
            datetime.fromisoformat(f"{end_day}T{end_clock}"))


def match_r1999_activity(db, source, revision, proposal, *, single_schedule):
    identity = _r1999_identity(proposal.title, revision, proposal.title_quote)
    start = proposal.start.day
    nearby = and_(
        Event.starts_on >= start - timedelta(days=120), Event.starts_on <= start + timedelta(days=120),
    )
    if single_schedule:
        nearby = or_(nearby, AnnouncementRevision.announcement_id == revision.announcement_id)
    candidates = game_event_rows(db, source, revision, Event.kind == "activity", nearby)
    original = _cited_original_window(revision)
    proposed_window = (
        _schedule_window(start, proposal.start.clock, proposal.end.day, proposal.end.clock)
        if proposal.end else None
    )
    exact = []
    adjusted = []
    for event, existing_source, evidence in candidates:
        if existing_source.key not in R1999_SOURCES or identity != _r1999_identity(
            event.title, evidence, event.evidence_excerpt or "",
        ):
            continue
        row = (event, existing_source, evidence)
        if same_schedule(event, proposal):
            exact.append(row)
            continue
        if single_schedule and evidence.announcement_id == revision.announcement_id and evidence.id != revision.id:
            adjusted.append(row)
            continue
        published_window = _schedule_window(event.starts_on, event.starts_at, event.ends_on, event.ends_at)
        if not (published_window and proposed_window):
            continue
        overlaps = max(published_window[0], proposed_window[0]) < min(published_window[1], proposed_window[1])
        shared_boundary = published_window[0] == proposed_window[0] or published_window[1] == proposed_window[1]
        if original == published_window or _cited_original_window(evidence) == proposed_window or (
            overlaps and shared_boundary
        ):
            adjusted.append(row)
    matches = exact or adjusted
    if len(matches) > 1:
        raise ValueError("找到多个同名且时间相近的日程，请复核来源")
    return (matches[0], bool(exact)) if matches else (None, False)
