import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from fastapi import Request, FastAPI, HTTPException, Query, Response
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, aliased, load_only

from apps.api.admin import review_router
from apps.api.banner_previews import (
    OFFICIAL_SOURCES,
    SchedulePreview,
    derive_manual_preview_aliases,
    normalize_preview_version,
    schedule_previews,
    with_community_updates,
)
from apps.api.calendar_visibility import activity_type, visible_on_calendar
from apps.api.community_forecasts import FEEDS, SNAPSHOT_ID, date_window, make_candidate_key, read_forecast_snapshot_full
from apps.api.db import make_engine
from apps.api.game_identity import MULTI_GAME_SOURCES, actual_game_name
from apps.api.game_registry import infer_pool_type
from apps.api.ical import calendar_feed
from apps.api.models import (
    Announcement,
    AnnouncementRevision,
    Event,
    EventProposalReview,
    EventRevision,
    ForecastDecision,
    ManualPreview,
    Source,
)
from apps.api.version_context import LOOKBACK, PERMANENT_BANNER, VersionContext, banner_phase_from_text
from apps.api.version_cycles import (
    estimate_cycle_versions,
    estimate_preview_version_end,
    is_major_version_event,
    resolve_version_end,
)
from workers.version_evidence import version_number, version_phase

app = FastAPI(title="国服二游资讯聚合")
engine = make_engine()
app.include_router(review_router(lambda: engine, lambda: upcoming_previews()))


@app.middleware("http")
async def public_cache(request: Request, call_next):
    response = await call_next(request)
    ttl = {"/events": 60, "/games": 600, "/schedule-previews": 60}.get(request.url.path)
    if ttl and request.method == "GET" and response.status_code == 200:
        response.headers.setdefault("Cache-Control", f"public, max-age=0, s-maxage={ttl}")
    return response


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/ready")
def ready():
    try:
        with Session(engine) as db:
            db.execute(select(AnnouncementRevision.archive_key).limit(0))
            db.execute(select(Announcement.official_url).limit(0))
    except SQLAlchemyError:
        raise HTTPException(503, "数据库尚未就绪") from None
    return {"status": "ready"}


def evidence(revision, event_key, excerpt, announcement):
    return {
        "id": revision.id, "title": revision.title, "url": announcement.public_url(revision.url),
        "observed_at": revision.observed_at,
        "excerpt": excerpt or next(
            (line.strip() for line in revision.body.splitlines()
             if line.strip().startswith(event_key + "|")),
            None,
        ),
    }


def is_story_version(item):
    return item.kind == "version" and item.title.startswith(("主线", "SideStory", "故事集"))


def event_fields(item, *, public_kind: str | None = None):
    story_period = is_story_version(item)
    spans_days = item.kind == "version" and not story_period and item.ends_on is not None and item.ends_on > item.starts_on
    excerpt = item.evidence_excerpt or ""
    end_hint = None
    if item.kind == "activity" and item.ends_on is None:
        if ("重构寻访" in item.title or "重构申领" in item.title) and "版本更新维护前" in excerpt:
            end_hint = "版本更新维护前"
        elif "武库申领" in item.title:
            if match := re.search(r"于(\d+)(?:次|期)「?特许寻访」?(?:活动)?后结束", excerpt):
                end_hint = f"{match.group(1)}次特许寻访后结束"
    return {
        "title": item.title, "kind": public_kind or item.kind, "starts_on": item.starts_on,
        "ends_on": None if spans_days else item.ends_on, "active": item.active,
        "starts_at": item.starts_at, "ends_at": None if spans_days else item.ends_at,
        **({"end_hint": end_hint} if end_hint else {}),
    }


def active_schedules():
    return select(Event, Source, AnnouncementRevision, Announcement).select_from(Event).join(
        AnnouncementRevision, Event.evidence_id == AnnouncementRevision.id,
    ).join(Announcement, AnnouncementRevision.announcement_id == Announcement.id).join(Source).where(
        Event.active.is_(True), Source.region == "CN",
    )


def is_public(row, hide_other_activities):
    event, source, revision, _ = row
    return visible_on_calendar(
        display_game_name(source, revision), event.kind, event.title, event.evidence_excerpt or "",
        hide_other_activities=hide_other_activities,
    )


def version_info(row):
    event = row[0]
    return {"id": event.id, "title": event.title, "number": version_number(event.title)}


ICON_LINE = re.compile(r"^图标：(https://\S+)$", re.MULTILINE)
ALLOWED_ICON_SUFFIXES = (
    ".tapimg.com", ".hycdn.cn", ".mihoyo.com", ".kurogame.com", ".bluepoch.com", ".wanmei.com",
)


def extract_icon_url(body: str) -> str | None:
    match = ICON_LINE.search(body or "")
    if not match:
        return None
    url = match.group(1).strip()
    host = (urlparse(url).hostname or "").lower()
    if any(host == suffix.lstrip(".") or host.endswith(suffix) for suffix in ALLOWED_ICON_SUFFIXES):
        return url
    return None


def display_game_name(source, revision) -> str:
    return actual_game_name(source, revision) or source.game


def public_kind_for(event, game_name: str) -> str:
    if event.kind == "activity" and activity_type(game_name, event.title, event.evidence_excerpt or "") == "banner":
        return "banner"
    return event.kind


def schedule(row, context):
    event, source, revision, announcement = row
    parent = (context.for_activity(row) if event.kind == "activity"
              else context.for_phase(row) if event.kind == "version" else None)
    game_name = display_game_name(source, revision)
    act_type = activity_type(game_name, event.title, event.evidence_excerpt or "") if event.kind == "activity" else None
    p_kind = "banner" if act_type == "banner" else event.kind
    return {
        "id": event.id, "game": game_name, "source": source.name,
        "icon_url": extract_icon_url(revision.body),
        "evidence": evidence(revision, event.event_key, event.evidence_excerpt, announcement),
        "version": version_info(parent) if parent else None,
        "version_phase": version_phase(event.title) if event.kind == "version" else None,
        "activity_type": act_type,
        "pool_type": infer_pool_type(game_name, event.title) if p_kind == "banner" else None,
        **({"banner_phase": context.for_banner_phase(row, parent)} if p_kind == "banner" else {}),
        **event_fields(event, public_kind=p_kind),
    }


def apply_confirmed_preview_metadata(schedules, previews):
    by_event = defaultdict(list)
    for preview in previews:
        if preview["event_id"] is not None:
            by_event[preview["event_id"]].append(preview)
    for item in schedules:
        matches = by_event.get(item["id"])
        if not matches:
            continue
        item["title"] = matches[-1]["title"]
        if (item["kind"] == "banner" and item["banner_phase"] in (None, "同期")
                and not PERMANENT_BANNER.search(item["title"])):
            phases = {banner_phase_from_text(preview["phase"]) for preview in matches}
            if len(phases) == 1:
                item["banner_phase"] = next(iter(phases)) or item["banner_phase"]


def schedule_context(db, start, end, query=None):
    query = active_schedules() if query is None else query
    rows = db.execute(query.where(
        Event.kind.in_(("version", "activity")),
        Event.starts_on >= start - min(LOOKBACK, start - date.min),
        Event.starts_on <= end + min(LOOKBACK, date.max - end),
    )).all()
    return VersionContext(
        (row for row in rows if row[0].kind == "version"),
        (row for row in rows if row[0].kind == "activity"),
    )


def _attach_version_spans(db, rows_by_id: dict[int, tuple], result: list[dict], previews: list[dict]):
    version_items = [item for item in result if item["kind"] == "version"]
    if not version_items:
        return
    min_start = min(item["starts_on"] for item in version_items)
    max_start = max(item["starts_on"] for item in version_items)
    span_rows = db.execute(active_schedules().where(
        Event.kind.in_(("version", "activity")),
        Event.starts_on >= min_start,
        Event.starts_on <= max_start + timedelta(days=120),
    )).all()
    major_starts_by_game: dict[str, list[date]] = defaultdict(list)
    activities_by_game: dict[str, list[tuple[date, date | None]]] = defaultdict(list)
    named_by_game_ver: dict[tuple[str, str], str] = {}
    for ev, src, rev, _ in span_rows:
        gname = display_game_name(src, rev)
        if ev.kind == "version" and is_major_version_event(ev, gname):
            major_starts_by_game[gname].append(ev.starts_on)
            ver = version_number(ev.title)
            quoted = re.search(r"「([^」]+)」", ev.title)
            if ver and quoted:
                named_by_game_ver.setdefault((gname, ver), quoted.group(1).strip())
        elif ev.kind == "activity":
            activities_by_game[gname].append((ev.starts_on, ev.ends_on))
    ffxiv_minor_cache: dict[str, str | None] = {}

    def _ffxiv_minor_name(base_minor: str) -> str | None:
        if base_minor in ffxiv_minor_cache:
            return ffxiv_minor_cache[base_minor]
        token = f"{base_minor}版本「"
        titles = db.scalars(
            select(AnnouncementRevision.title)
            .join(Announcement)
            .where(Announcement.source_key == "ffxiv-cn", AnnouncementRevision.title.contains(token))
            .order_by(AnnouncementRevision.id.desc())
            .limit(3)
        ).all()
        found = None
        for raw_title in titles:
            m = re.search(rf"{re.escape(base_minor)}\s*版本「([^」]+)」", raw_title)
            if m:
                found = m.group(1).strip()
                break
        ffxiv_minor_cache[base_minor] = found
        return found

    preview_days_by_game: dict[str, list[date]] = defaultdict(list)
    for preview in previews:
        if preview.get("kind") != "version" or preview.get("status") != "official_preview":
            continue
        day_str = preview.get("announced_on")
        if day_str:
            try:
                preview_days_by_game[preview["game"]].append(date.fromisoformat(day_str))
            except ValueError:
                continue
    for item in version_items:
        row = rows_by_id.get(item["id"])
        if not row:
            continue
        ev = row[0]
        gname = item["game"]
        major = is_major_version_event(ev, gname)
        if major and "「" not in item["title"]:
            ver = version_number(item["title"])
            if ver:
                resolved_name = named_by_game_ver.get((gname, ver))
                if not resolved_name and gname == "最终幻想14":
                    minor_match = re.fullmatch(r"(\d+\.\d)\d+", ver)
                    if minor_match:
                        resolved_name = _ffxiv_minor_name(minor_match.group(1))
                if resolved_name:
                    qual = re.search(r"（(?:预计|暂定|待定)）$", item["title"])
                    keep_qual = "" if gname == "最终幻想14" else (qual.group(0) if qual else "")
                    item["title"] = f"{ver}版本「{resolved_name}」" + keep_qual
        end_day, is_est = resolve_version_end(
            ev,
            gname,
            same_game_major_starts=major_starts_by_game.get(gname, []),
            same_game_activities=activities_by_game.get(gname, []),
            next_preview_days=preview_days_by_game.get(gname, []),
        )
        item["is_major_version"] = major
        item["version_ends_on"] = end_day.isoformat() if end_day else None
        item["version_ends_estimated"] = is_est


@app.get("/events")
def events(start: date, end: date | None = None,
           kind: Literal["launch", "version", "livestream", "banner", "activity"] | None = None,
           hide_other_activities: bool = False,
           include_ongoing_versions: bool = False):
    if end is not None and (start >= end or (end - start).days > 100):
        raise HTTPException(422, "日期范围必须在 1 至 100 天之间")
    end = end or (start + timedelta(days=min(100, (date.max - start).days)))
    next_event, next_announcement = aliased(Event), aliased(Announcement)
    maintenance_already_started = select(next_event.id).join(
        next_announcement, next_event.announcement_id == next_announcement.id,
    ).where(next_announcement.source_key == "endfield-cn", next_event.kind == "version",
            next_event.active.is_(True), next_event.starts_on > Event.starts_on,
            next_event.starts_on < start).exists()
    open_reconstruction = and_(
        Source.game == "明日方舟：终末地", Event.kind == "activity", Event.ends_on.is_(None),
        or_(Event.title.contains("重构寻访"), Event.title.contains("重构申领")),
        Event.evidence_excerpt.contains("版本更新维护前"), ~maintenance_already_started,
    )
    open_arsenal = and_(
        Source.game == "明日方舟：终末地", Event.kind == "activity", Event.ends_on.is_(None),
        Event.title.contains("武库申领"),
        Event.evidence_excerpt.contains("特许寻访"),
        Event.starts_on >= start - timedelta(days=90),
    )
    ongoing_version_clause = and_(
        Event.kind == "version",
        Event.starts_on >= start - timedelta(days=90),
        Event.starts_on < start,
    )
    date_clauses = [func.coalesce(Event.ends_on, Event.starts_on) >= start, open_reconstruction, open_arsenal]
    if include_ongoing_versions and kind in (None, "version"):
        date_clauses.append(ongoing_version_clause)
    query = active_schedules().where(
        or_(*date_clauses),
        Event.starts_on < end,
    )
    if kind in ("launch", "version", "livestream"):
        query = query.where(Event.kind == kind)
    elif kind in ("banner", "activity"):
        query = query.where(Event.kind == "activity")
    with Session(engine) as db:
        rows = []
        for row in db.execute(query.order_by(Event.starts_on, Event.id)):
            ev, src, rev, _ = row
            gname = display_game_name(src, rev)
            # Maintenance and ordinary updates are release-day milestones.
            if ev.kind == "version" and ev.starts_on < start:
                is_arknights_story = src.game == "明日方舟" and is_story_version(ev)
                if not is_arknights_story and not (include_ongoing_versions and is_major_version_event(ev, gname)):
                    continue
            if not is_public(row, hide_other_activities):
                continue
            if kind in ("banner", "activity") and public_kind_for(ev, gname) != kind:
                continue
            rows.append(row)
        if not rows:
            return []
        earliest = min(row[0].starts_on for row in rows)
        context = schedule_context(db, earliest, max(row[0].starts_on for row in rows))
        rows_by_id = {row[0].id: row for row in rows}
        result = [
            schedule(row, context) for row in rows
            if row[0].kind != "version" or context.canonical[row[0].id][0].id == row[0].id
        ]
        previews = _schedule_preview_rows(start) if any(item["kind"] in {"banner", "version"} for item in result) else []
        if previews:
            apply_confirmed_preview_metadata(result, previews)
        _attach_version_spans(db, rows_by_id, result, previews)
        if include_ongoing_versions:
            latest_started_by_game: dict[str, date] = {}
            for item in result:
                if item["kind"] == "version" and item.get("is_major_version") and item["starts_on"] <= start:
                    prev = latest_started_by_game.get(item["game"])
                    if prev is None or item["starts_on"] > prev:
                        latest_started_by_game[item["game"]] = item["starts_on"]
            filtered = []
            for item in result:
                if item["kind"] == "version" and item["starts_on"] < start:
                    row = rows_by_id.get(item["id"])
                    is_arknights_story = bool(row and row[1].game == "明日方舟" and is_story_version(row[0]))
                    ver_end = item.get("version_ends_on")
                    if not ver_end or ver_end < start.isoformat():
                        continue
                    if not is_arknights_story and item["starts_on"] < latest_started_by_game.get(item["game"], item["starts_on"]):
                        continue
                filtered.append(item)
            result = filtered
    return result


@app.get("/calendar.ics")
def calendar_subscription(
    game: Annotated[list[str] | None, Query()] = None,
    kind: Annotated[list[Literal["launch", "version", "livestream", "banner", "activity"]] | None, Query()] = None,
    include_previews: bool = False,
):
    now = datetime.now(timezone.utc)
    today = now.astimezone(ZoneInfo("Asia/Shanghai")).date()
    start = today - timedelta(days=7)
    rows = [row for row in events(start, start + timedelta(days=100))
            if (not game or row["game"] in game) and (not kind or row["kind"] in kind)]
    with Session(engine) as db:
        latest_revisions = select(func.max(EventRevision.id))
        latest_revisions = latest_revisions.where(EventRevision.event_id.in_([row["id"] for row in rows]))
        latest_revisions = latest_revisions.group_by(EventRevision.event_id)
        latest_changes = {
            event_id: (sequence, observed_at)
            for event_id, sequence, observed_at in db.execute(
                select(EventRevision.event_id, EventRevision.id, AnnouncementRevision.observed_at)
                .join(AnnouncementRevision, EventRevision.evidence_id == AnnouncementRevision.id)
                .where(EventRevision.id.in_(latest_revisions))
            )
        } if rows else {}
    previews = []
    if include_previews:
        for row in upcoming_previews(today):
            preview_day = row["announced_on"] or row["estimated_on"]
            if (row["event_id"] is None and preview_day and (not game or row["game"] in game)
                    and (not kind or row["kind"] in kind)
                    and start <= date.fromisoformat(preview_day) < start + timedelta(days=100)):
                previews.append({**row, "day": preview_day})
    return Response(calendar_feed(rows, previews, now, latest_changes), media_type="text/calendar",
                    headers={"Cache-Control": "public, max-age=300"})


@app.get("/banner-previews")
def upcoming_banners(as_of: date | None = None):
    return upcoming_previews(as_of, kind="banner")


@app.get("/schedule-previews")
def upcoming_previews(as_of: date | None = None, kind: Literal["banner", "version"] | None = None):
    today = as_of or datetime.now(ZoneInfo("Asia/Shanghai")).date()
    return _schedule_preview_rows(today, kind, include_cycle_estimates=True)


def _schedule_preview_rows(today, kind=None, *, include_cycle_estimates=False):
    with Session(engine) as db:
        return _read_schedule_previews(db, today, kind, include_cycle_estimates=include_cycle_estimates)


def _read_schedule_previews(db, today, kind=None, *, include_cycle_estimates=False):
    from workers.collectors.starrail_special import SOURCE as special_source, picture_opening, topic_payload
    from workers.ocr_recap_extract import extract_starrail_recap_previews
    from workers.processors.proposals import announcement_reference_day
    from workers.version_evidence import version_number

    latest_revisions = select(func.max(AnnouncementRevision.id)).group_by(AnnouncementRevision.announcement_id)
    snapshots = db.execute(
        select(AnnouncementRevision.body, Source, Announcement.observed_at).select_from(AnnouncementRevision)
        .join(Announcement).join(Source).where(
            Source.key.in_(FEEDS), Source.region == "CN", Announcement.external_id == SNAPSHOT_ID,
            AnnouncementRevision.id.in_(latest_revisions),
        )
    ).all()
    decisions = {
        item.candidate_key: item
        for item in db.scalars(select(ForecastDecision))
    }
    catalog = with_community_updates(snapshots, decisions)
    if kind != "version":
        topics = db.scalars(select(AnnouncementRevision).join(Announcement).where(
            Announcement.source_key == special_source["source_key"],
            AnnouncementRevision.id.in_(latest_revisions),
        ).order_by(AnnouncementRevision.id.desc()))
        seen_specials = set()
        for revision in topics:
            data = topic_payload(revision.body)
            if not data or not data.get("pools") or data["version"] in seen_specials:
                continue
            seen_specials.add(data["version"])
            observed = date.fromisoformat(data["observed_day"])
            expires = observed + timedelta(days=65)
            if today > expires:
                continue
            for index, pool in enumerate(data["pools"]):
                announced = pool.get("starts_on") or picture_opening(
                    (revision.ocr_images or {}).get(pool.get("picture")), observed,
                )
                pool_end = pool.get("ends_on")
                latest_day = max(expires.isoformat(), pool_end) if pool_end else expires.isoformat()
                catalog.append(SchedulePreview(
                    id=f"starrail-special-{data['version']}-{index}", game=special_source["game"],
                    version=data["version"], title=pool["title"], aliases=(pool["target"],),
                    earliest=observed.isoformat(), latest=latest_day,
                    source=special_source["source_name"], url=revision.url,
                    pool=pool["pool"], phase=pool["phase"], official=True, anchor_undated=False,
                    announced_on=announced,
                    starts_at=pool.get("starts_at"),
                    ends_on=pool_end,
                    ends_at=pool.get("ends_at"),
                    estimate=None if announced else "具体跃迁时段待官方公告",
                ))
        recaps = db.execute(
            select(AnnouncementRevision, Source, Announcement)
            .select_from(AnnouncementRevision)
            .join(Announcement).join(Source)
            .where(
                Announcement.source_key == "starrail-cn-bili",
                AnnouncementRevision.id.in_(latest_revisions),
                AnnouncementRevision.ocr_text.is_not(None),
                AnnouncementRevision.ocr_text.contains("跃迁情报"),
            )
            .order_by(AnnouncementRevision.id.desc())
            .limit(4)
        ).all()
        for revision, source, announcement in recaps:
            version = version_number(revision.title)
            if not version or version in seen_specials:
                continue
            pools = extract_starrail_recap_previews(revision.title, revision.ocr_text)
            if not pools:
                continue
            observed = announcement_reference_day(revision.body, revision.observed_at)
            expires = observed + timedelta(days=65)
            if today > expires:
                continue
            seen_specials.add(version)
            public_url = announcement.public_url(revision.url)
            for index, pool in enumerate(pools):
                catalog.append(SchedulePreview(
                    id=f"starrail-recap-{version}-{index}", game=special_source["game"],
                    version=version, title=pool["title"], aliases=(pool["target"],),
                    earliest=observed.isoformat(), latest=expires.isoformat(),
                    source=source.name, url=public_url,
                    pool=pool["pool"], phase=pool["phase"], official=True, anchor_undated=True,
                ))
    for item in db.scalars(select(ManualPreview).order_by(ManualPreview.id)):
        if item.game not in OFFICIAL_SOURCES or item.kind not in {"banner", "version"}:
            continue
        earliest_day, latest_day = date_window(item.day)
        aliases = tuple(derive_manual_preview_aliases(item.kind, item.title, item.aliases)) or (item.title,)
        catalog.append(SchedulePreview(
            id=f"manual-{item.id}",
            game=item.game,
            version=normalize_preview_version(item.version),
            kind=item.kind,
            phase=(item.phase or "") if item.kind == "banner" else "",
            pool=(item.pool if item.pool in {"role", "weapon"} else "role") if item.kind == "banner" else "",
            title=item.title,
            aliases=aliases,
            earliest=earliest_day,
            latest=latest_day,
            source=item.source,
            url=item.url,
            estimate=item.estimate,
            estimated_on=None if item.official else item.day,
            announced_on=item.day if item.official else None,
            official=bool(item.official),
        ))
    active = [preview for preview in catalog if today.isoformat() <= preview.latest
              and (kind is None or preview.kind == kind)]
    previews: list[dict] = []
    if active:
        sources = set().union(*(OFFICIAL_SOURCES[preview.game] for preview in active))
        earliest = date.fromisoformat(min(preview.earliest for preview in catalog))
        latest = date.fromisoformat(max(preview.latest for preview in catalog))
        rows = db.execute(active_schedules().where(
            (Source.key.in_(sources)) | (Event.kind == "launch"),
            Event.kind.in_({"activity", "version", "launch"}),
            Event.starts_on >= earliest, Event.starts_on <= latest,
        )).all()
        announcements = db.execute(
            select(AnnouncementRevision, Source, Announcement).select_from(AnnouncementRevision)
            .join(Announcement).join(Source).where(
                Source.key.in_(sources), Source.region == "CN",
                AnnouncementRevision.content_kind.in_(("official_article", "official_media")),
                AnnouncementRevision.observed_at >= (earliest - timedelta(days=30)).isoformat(),
                AnnouncementRevision.id.in_(latest_revisions),
            )
        ).all()
        previews = schedule_previews(rows, announcements, active, catalog)
    if include_cycle_estimates and kind in (None, "version"):
        recent_versions = db.execute(active_schedules().where(
            Event.kind == "version",
            Event.starts_on >= today - timedelta(days=90),
        )).all()
        previews.extend(estimate_cycle_versions(recent_versions, previews, today))
    for preview in previews:
        if preview.get("kind") == "version" and not preview.get("version_ends_on"):
            raw_start = preview.get("announced_on") or preview.get("estimated_on") or preview.get("starts_on")
            start_iso = raw_start.isoformat() if isinstance(raw_start, date) else raw_start
            ver_end, is_est = estimate_preview_version_end(preview["game"], start_iso)
            preview["version_ends_on"] = ver_end
            preview["version_ends_estimated"] = is_est
    return previews


@app.get("/events/{event_id}/relations")
def event_relations(event_id: int, hide_other_activities: bool = True):
    with Session(engine) as db:
        return _event_relations(db, event_id, hide_other_activities)


def _event_relations(db, event_id, hide_other_activities, *, row=None, context=None):
    if row is None:
        row = db.execute(active_schedules().where(Event.id == event_id)).first()
    if row is None or not is_public(row, hide_other_activities):
        raise HTTPException(404, "事件不存在")
    event, source, revision, _ = row
    if event.kind not in ("activity", "version"):
        return {"version": None, "activities": [], "phases": [], "sources": []}
    game = actual_game_name(source, revision)
    if game is None:
        return {"version": None, "activities": [], "phases": [], "sources": []}
    query = active_schedules().where((Source.game == game) | Source.key.in_(MULTI_GAME_SOURCES))
    if context is None:
        context = schedule_context(db, event.starts_on, event.starts_on, query)
    if event.kind == "activity":
        parent = context.for_activity(row)
        parent_schedule = schedule(parent, context) if parent else None
        if parent_schedule and parent:
            _attach_version_spans(db, {parent[0].id: parent}, [parent_schedule], [])
        return {"version": parent_schedule, "activities": [], "phases": [], "sources": []}
    canonical = context.canonical[event.id]
    primary = canonical[0]
    parent = context.for_phase(canonical)
    activities = db.execute(query.where(
        Event.kind == "activity", Event.starts_on >= primary.starts_on,
        Event.starts_on <= primary.starts_on + LOOKBACK,
    ).order_by(Event.starts_on, Event.id))
    parent_schedule = schedule(parent, context) if parent else None
    phase_rows = [
        phase for phase in context.by_game[game]
        if (match := context.for_phase(phase)) and match[0].id == primary.id
    ]
    phase_schedules = [schedule(phase, context) for phase in phase_rows]
    span_rows_by_id = {phase[0].id: phase for phase in phase_rows}
    span_items = list(phase_schedules)
    if parent_schedule and parent:
        span_rows_by_id[parent[0].id] = parent
        span_items.append(parent_schedule)
    if span_items:
        _attach_version_spans(db, span_rows_by_id, span_items, [])
    return {
        "version": parent_schedule,
        "activities": [schedule(activity, context) for activity in activities
                       if is_public(activity, hide_other_activities) and (match := context.for_activity(activity))
                       and match[0].id == primary.id],
        "phases": phase_schedules,
        "sources": [evidence(other[2], other[0].event_key, other[0].evidence_excerpt, other[3])
                    for other in context.same_version_sources[primary.id]],
    }



@app.get("/health/collectors")
def collector_health():
    from apps.api.models import CollectionRun
    from workers.collection_config import paused_collection_sources
    from workers.collectors.gacha_core import load_gacha_core_health

    with Session(engine) as db:
        sources = list(db.scalars(select(Source).where(Source.region == "CN").order_by(Source.key)))
        source_games = {source.key: source.game for source in sources}
        source_games.update({key: feed.game for key, feed in FEEDS.items()})
        latest_revisions = select(func.max(AnnouncementRevision.id)).group_by(AnnouncementRevision.announcement_id)
        decisions = {item.candidate_key: item for item in db.scalars(select(ForecastDecision))}
        pending_by_source: dict[str, int] = {}
        for body, source_key in db.execute(
            select(AnnouncementRevision.body, Announcement.source_key).select_from(AnnouncementRevision)
            .join(Announcement).where(
                Announcement.source_key.in_(FEEDS), Announcement.external_id == SNAPSHOT_ID,
                AnnouncementRevision.id.in_(latest_revisions),
            )
        ):
            try:
                _, pending_rows = read_forecast_snapshot_full(body)
            except (TypeError, ValueError, KeyError):
                continue
            unresolved = 0
            for item in pending_rows:
                cand_key = item.get("candidate_key") or make_candidate_key(
                    source_key, item["version"], item.get("phase", ""), item.get("raw_slug") or item["id"],
                )
                if cand_key not in decisions:
                    unresolved += 1
            pending_by_source[source_key] = unresolved

        runs_summary = []
        paused = paused_collection_sources()
        for source_key, game in sorted(source_games.items()):
            last = db.scalar(
                select(CollectionRun)
                .where(CollectionRun.source_key == source_key)
                .order_by(CollectionRun.id.desc())
                .limit(1)
            )
            entry = {
                "source_key": source_key,
                "game": game,
                "status": "paused" if source_key in paused else last.status if last else "never",
                "finished_at": last.finished_at if last else None,
                "error_code": last.error_code if last else None,
            }
            if source_key in FEEDS:
                entry["pending_count"] = pending_by_source.get(source_key, 0)
            runs_summary.append(entry)
    return {
        "sources": runs_summary,
        "gacha_core": load_gacha_core_health(),
    }


@app.get("/games")
def games() -> list[str]:
    with Session(engine) as db:
        evidence = active_schedules().where(Event.kind.in_(("version", "activity")))
        has_version_or_activity = set(db.scalars(
            evidence.where(
                Source.key.not_in(MULTI_GAME_SOURCES),
                Source.game != "",
            )
            .with_only_columns(Source.game, maintain_column_froms=True)
            .distinct(),
        ))
        aggregate_evidence = evidence.where(
            Source.key == "gacha-core-cn",
        ).with_only_columns(Source, AnnouncementRevision, maintain_column_froms=True).options(
            load_only(Source.key, Source.game),
            load_only(AnnouncementRevision.id, AnnouncementRevision.body),
        ).distinct()
        aggregate_games = {
            game for source, revision in db.execute(aggregate_evidence)
            if (game := actual_game_name(source, revision)) is not None
        }
        return sorted(has_version_or_activity | aggregate_games)


@app.get("/events/{event_id}/history")
def history(event_id: int, hide_other_activities: bool = True):
    with Session(engine) as db:
        return _event_history(db, event_id, hide_other_activities)


def _event_history(db, event_id, hide_other_activities, *, row=None):
    if row is None:
        row = db.execute(active_schedules().where(Event.id == event_id)).first()
    if row is None or not is_public(row, hide_other_activities):
        raise HTTPException(404, "事件不存在")
    event = row[0]
    query = select(EventRevision, AnnouncementRevision, Announcement, Source).select_from(EventRevision).join(
        AnnouncementRevision, EventRevision.evidence_id == AnnouncementRevision.id,
    ).join(Announcement).join(Source).where(EventRevision.event_id == event_id).order_by(EventRevision.id.desc())
    related = defaultdict(dict)
    sources = select(EventProposalReview, AnnouncementRevision, Source, Announcement).join(
        AnnouncementRevision, EventProposalReview.announcement_revision_id == AnnouncementRevision.id,
    ).join(Announcement).join(Source).where(
        EventProposalReview.event_id == event_id,
        EventProposalReview.linked_event_revision_id.is_not(None),
    ).order_by(EventProposalReview.id.desc())
    for review, revision, linked_source, linked in db.execute(sources):
        related[review.linked_event_revision_id].setdefault(
            revision.announcement_id,
            {"source": linked_source.name, **evidence(revision, event.event_key, review.linked_evidence_excerpt, linked)},
        )
    changes = []
    previous = None
    for change, revision, announcement, source in db.execute(query):
        proof = evidence(revision, event.event_key, change.evidence_excerpt, announcement)
        game = display_game_name(source, revision)
        fields = event_fields(change, public_kind=public_kind_for(change, game))
        # Cosmetic title normalizations and excerpt enrichments on the same announcement and schedule should not duplicate history entries.
        schedule_signature = (
            change.kind,
            fields["starts_on"],
            fields["starts_at"],
            fields["ends_on"],
            fields["ends_at"],
            fields.get("end_hint"),
            fields["active"],
        )
        identity = (announcement.id, proof["url"], proof["title"], schedule_signature)
        if identity == previous:
            linked = {item["id"]: item for item in changes[-1]["related_sources"]}
            for item in related[change.id].values():
                linked.setdefault(item["id"], item)
            changes[-1]["related_sources"] = list(linked.values())
            continue
        changes.append({
            "id": change.id, "evidence": proof, "related_sources": list(related[change.id].values()), **fields,
        })
        previous = identity
    return changes


@app.get("/events/{event_id}/detail")
def event_detail(event_id: int):
    with engine.connect() as connection, Session(bind=connection) as db:
        # PostgreSQL's default READ COMMITTED takes a new snapshot per statement.
        if connection.dialect.name == "postgresql":
            connection.execution_options(isolation_level="REPEATABLE READ")
        elif connection.dialect.name == "sqlite":
            # sqlite3 legacy transaction mode does not begin on a SELECT.
            connection.exec_driver_sql("BEGIN")
        row = db.execute(active_schedules().where(Event.id == event_id)).first()
        if row is None or not is_public(row, False):
            return {"status": "unavailable"}
        event, source, revision, _ = row
        game = display_game_name(source, revision)
        query = active_schedules().where((Source.game == game) | Source.key.in_(MULTI_GAME_SOURCES))
        context = schedule_context(db, event.starts_on, event.starts_on, query)
        item = schedule(row, context)
        relations = _event_relations(db, event_id, False, row=row, context=context)
        changes = _event_history(db, event_id, False, row=row)
        if item["kind"] in {"banner", "version"}:
            previews = _read_schedule_previews(db, event.starts_on, item["kind"])
            apply_confirmed_preview_metadata([item], previews)
            if item["kind"] == "version":
                _attach_version_spans(db, {event.id: row}, [item], previews)
        return {"status": "available", "schedule": item, "relations": relations, "changes": changes}
