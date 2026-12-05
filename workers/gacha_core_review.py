import re
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.models import Announcement, Event
from workers.official_review import review_official_source
from workers.processors.proposals import Proposals, ground_proposals

GC_RANGE = re.compile(
    r"^(?:卡池时间|活动时间)：(\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2}) ~ (\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2})$",
    re.MULTILINE,
)


ROTATION_DAY = re.compile(r"^轮换征集更新日期：(\d{4}-\d{2}-\d{2})$", re.MULTILINE)


def gacha_core_candidates(title: str, body: str):
    official = any(line.startswith(("官方游戏内公告 #", "官方 TapTap 公告：")) for line in body.splitlines())
    match = GC_RANGE.search(body)
    rotation_day = ROTATION_DAY.search(body) if official and title.startswith("轮换征集更新 · ") else None
    if not match and not rotation_day:
        return []
    line = (match or rotation_day).group(0)

    def evidence(prefix):
        return next((row.removeprefix(prefix) for row in body.splitlines() if row.startswith(prefix)), line)

    end = None
    try:
        if match:
            y1, m1, d1, h1, mi1, y2, m2, d2, h2, mi2 = match.groups()
            start_day = date(int(y1), int(m1), int(d1))
            end_day = date(int(y2), int(m2), int(d2))
            if end_day < start_day or end_day - start_day > timedelta(days=120):
                return []
            clock = f"{h1}:{mi1}"
            end = {"day": end_day, "clock": f"{h2}:{mi2}",
                   "quote": evidence("公告结束原文：") if official else line, "year_inferred": official}
        else:
            start_day = date.fromisoformat(rotation_day[1])
            clock = None
    except ValueError:
        return []
    up_line = next((row.strip() for row in body.splitlines() if row.strip().startswith("UP角色：")), None)
    data = {
        "kind": "activity",
        "title": title,
        "title_quote": up_line or title,
        "start": {"day": start_day, "clock": clock,
                  "quote": evidence("公告开始原文：") if official else line, "year_inferred": official},
        "end": end,
    }
    try:
        return ground_proposals(Proposals.model_validate({"events": [data]}), body, title)
    except ValueError:
        return []


R1999_OFFICIAL_SOURCES = ("re1999-cn", "re1999-cn-weibo")
BRACKETED_TITLE = re.compile(r"^(?:「([^」]+)」|【([^】]+)】)(.*)$")


def _existing_r1999_windows(engine):
    """Do not generate a second card for a schedule already published from CN notices."""
    with Session(engine) as db:
        rows = db.scalars(select(Event).join(Announcement).where(
            Announcement.source_key.in_(R1999_OFFICIAL_SOURCES),
            Event.active.is_(True), Event.kind == "activity",
        ))
        windows = set()
        for event in rows:
            if not (event.starts_at and event.ends_on and event.ends_at):
                continue
            window = (event.starts_on.isoformat(), event.starts_at, event.ends_on.isoformat(), event.ends_at)
            windows.add((event.title, False, *window))
            if match := BRACKETED_TITLE.fullmatch(event.title):
                name = match[1] or match[2]
                suffix = match[3]
                if suffix.startswith("活动即将开启"):
                    windows.add((name, False, *window))
                elif suffix.startswith(("签到活动", "签到奖励活动")):
                    windows.add((name, True, *window))
        return windows


def run_gacha_core_review(engine):
    windows = _existing_r1999_windows(engine)

    def extract(title, body):
        candidates = gacha_core_candidates(title, body)
        if not candidates or not body.startswith("游戏：重返未来：1999\n") or "官方游戏内公告 #" not in body:
            return candidates
        event = candidates[0]
        start, end = event["start"], event["end"]
        if not end:
            return candidates
        window = (start["day"], start["clock"], end["day"], end["clock"])
        direct = (title, False, *window)
        signup = (title, True, *window)
        if direct in windows or ("活动分类：签到活动" in body.splitlines() and signup in windows):
            return []
        return candidates

    return review_official_source(
        engine,
        "gacha-core-cn",
        "gacha-core-v1",
        "自动审核 · gacha-calendar-core",
        extract,
    )
