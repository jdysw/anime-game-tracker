from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import aliased

from apps.api.banner_previews import OFFICIAL_SOURCES, PREVIEWS
from apps.api.game_identity import MULTI_GAME_SOURCES, actual_game_name
from apps.api.models import Announcement, AnnouncementRevision, CollectionRun, Event, EventProposalReview, ManualPreview, Source
from workers.collection_runs import RUN_TIMEOUT, error_message, timestamp
from workers.collection_config import paused_collection_sources
from workers.reservation_status import missing_reservations
from apps.api.title_normalization import resolve_public_kind


def recent_launch_leads(db, *, now=None):
    cutoff = timestamp((now or datetime.now(timezone.utc)) - timedelta(days=30))
    snapshots = db.scalars(select(CollectionRun.counts).where(
        CollectionRun.source_key.in_(("launch-discovery-cn", "launch-17173-cn")), CollectionRun.status == "succeeded",
        or_(CollectionRun.finished_at >= cutoff, CollectionRun.started_at >= cutoff),
    ).order_by(CollectionRun.id.desc()))
    leads = {}
    for snapshot in snapshots:
        for item in (snapshot or {}).get("launch_leads", []):
            leads.setdefault(item["game_id"], item)
    if not leads:
        return []
    published = dict(db.execute(select(Source.key, Event.id).select_from(Source)
        .join(Announcement, Announcement.source_key == Source.key)
        .join(AnnouncementRevision, AnnouncementRevision.announcement_id == Announcement.id)
        .join(EventProposalReview, EventProposalReview.announcement_revision_id == AnnouncementRevision.id)
        .join(Event, Event.id == EventProposalReview.event_id).where(
        Source.key.in_(["manual-launch-" + key for key in leads]),
        Event.kind == "launch", Event.active.is_(True),
    ).order_by(EventProposalReview.id)).all())
    grouped = {}
    for key, item in leads.items():
        name = "".join(item["name"].split()).casefold()
        event_id = published.get("manual-launch-" + key)
        if name not in grouped or event_id:
            grouped[name] = {**item, "published_event_id": event_id}
    return list(grouped.values())


def coverage_matrix(db, previews, *, today=None):
    today = today or datetime.now(ZoneInfo("Asia/Shanghai")).date()
    kinds = ("launch", "version", "banner", "activity")
    official = {}
    games = set(OFFICIAL_SOURCES)
    rows = db.execute(select(Event, Source, AnnouncementRevision).select_from(Event)
        .join(AnnouncementRevision, Event.evidence_id == AnnouncementRevision.id)
        .join(Announcement, AnnouncementRevision.announcement_id == Announcement.id)
        .join(Source)
        .where(Event.active.is_(True), Source.region == "CN",
               func.coalesce(Event.ends_on, Event.starts_on) >= today - timedelta(days=30),
               Event.starts_on < today + timedelta(days=100))
        .order_by(Event.starts_on.desc(), Event.id.desc()))
    for event, source, revision in rows:
        game = actual_game_name(source, revision)
        if not game:
            continue
        kind = resolve_public_kind(game, event.kind, event.title, event.evidence_excerpt or "")
        if kind in kinds:
            games.add(game)
            official.setdefault((game, kind), {"date": event.starts_on, "source": source.name, "event_id": event.id})
    for game in db.scalars(select(Source.game).where(
        Source.region == "CN", Source.game != "", Source.key.not_in((*MULTI_GAME_SOURCES, "launch-discovery-cn")),
    )):
        if game not in {"新游开服", "前瞻直播", "聚合卡池"}:
            games.add(game)
    forecast = {}
    for item in previews:
        if item.get("event_id") is None:
            games.add(item["game"])
            key = (item["game"], item["kind"])
            state = "official_preview" if item["status"] == "official_preview" else "forecast"
            if key not in forecast or (state == "official_preview" and forecast[key]["state"] == "forecast"):
                forecast[key] = {"state": state, "date": item["announced_on"] or item["estimated_on"],
                                 "source": item["source"]}
    return [{
        "game": game,
        "types": {
            kind: ({"state": "official", **official[game, kind]} if (game, kind) in official
                   else forecast[game, kind] if (game, kind) in forecast
                   else {"state": "missing"})
            for kind in kinds
        },
    } for game in sorted(games)]


def coverage_gaps(db, *, today: date | None = None) -> list[dict]:
    """Detect games that had a recent livestream or upcoming banner preview without a version schedule."""
    today = today or datetime.now(ZoneInfo("Asia/Shanghai")).date()
    recent_livestreams = db.execute(
        select(Event, Source, AnnouncementRevision)
        .join(AnnouncementRevision, Event.evidence_id == AnnouncementRevision.id)
        .join(Announcement, AnnouncementRevision.announcement_id == Announcement.id)
        .join(Source)
        .where(
            Event.active.is_(True),
            Event.kind == "livestream",
            Source.region == "CN",
            Event.starts_on >= today - timedelta(days=3),
            Event.starts_on <= today,
        )
    ).all()

    upcoming_versions = db.execute(
        select(Event, Source, AnnouncementRevision)
        .join(AnnouncementRevision, Event.evidence_id == AnnouncementRevision.id)
        .join(Announcement, AnnouncementRevision.announcement_id == Announcement.id)
        .join(Source)
        .where(
            Event.active.is_(True),
            Event.kind == "version",
            Source.region == "CN",
            Event.starts_on >= today,
            Event.starts_on <= today + timedelta(days=45),
        )
    ).all()
    games_with_version_event = {
        actual_game_name(source, rev) or source.game
        for _, source, rev in upcoming_versions
    }

    manual_version_games = set(db.scalars(
        select(ManualPreview.game).where(
            ManualPreview.kind == "version",
            ManualPreview.day >= today.isoformat(),
        )
    ))
    catalog_version_games = {
        item.game for item in PREVIEWS
        if item.kind == "version" and item.latest >= today.isoformat()
    }
    covered_version_games = games_with_version_event | manual_version_games | catalog_version_games

    gaps: list[dict] = []
    seen: set[str] = set()
    for event, source, rev in recent_livestreams:
        game = actual_game_name(source, rev) or source.game
        if game in covered_version_games or game in seen:
            continue
        seen.add(game)
        gaps.append({
            "game": game,
            "reason": f"近期前瞻直播（{event.starts_on.isoformat()}）已结束，但尚无对应版本更新日期",
            "hint": "可在「预测候选」中一键补录官方版本预告，或等待官方公告抓取。",
        })

    for item in PREVIEWS:
        if item.kind == "banner" and item.latest >= today.isoformat():
            if item.game not in covered_version_games and item.game not in seen:
                seen.add(item.game)
                gaps.append({
                    "game": item.game,
                    "reason": f"存在 {item.version} 卡池预告，但缺少对应版本更新条目",
                    "hint": "建议在「预测候选」中补充该版本更新日期。",
                })
    return gaps


def collection_status(db, *, before=None):
    run = CollectionRun
    next_attempt = aliased(run)
    cutoff = timestamp(datetime.now(timezone.utc) - RUN_TIMEOUT)
    retry_arrived = select(next_attempt.id).where(
        next_attempt.task_id == run.task_id, next_attempt.attempt > run.attempt,
    ).exists()
    interrupted = or_(
        and_(run.status == "running", run.started_at <= cutoff),
        and_(run.status == "retrying", run.finished_at <= cutoff, ~retry_arrived),
    )
    status = case((interrupted, "interrupted"), else_=run.status)
    code = case((interrupted, "interrupted"), else_=run.error_code)
    query = select(
        run.id, run.source_key, run.task_id, run.trigger, run.attempt,
        run.started_at, run.finished_at, status.label("status"), code.label("error_code"), run.counts,
    )
    latest = query.add_columns(func.row_number().over(
        partition_by=run.source_key, order_by=run.id.desc(),
    ).label("position")).where(status.in_(("succeeded", "partial", "stale", "failed", "interrupted"))).subquery()
    latest_results = select(
        latest.c.id, latest.c.source_key, latest.c.task_id, latest.c.trigger, latest.c.attempt,
        latest.c.started_at, latest.c.finished_at, latest.c.status, latest.c.error_code, latest.c.counts,
    ).where(latest.c.position == 1).order_by(latest.c.id.desc())
    results = [describe(row) for row in db.execute(latest_results).mappings()]
    paused = paused_collection_sources()
    current_results = [row for row in results if row["source_key"] not in paused]
    discovery = db.execute(query.where(
        run.source_key == "launch-discovery-cn", run.status == "succeeded",
    ).order_by(run.id.desc()).limit(1)).mappings().first()
    history_query = query.where(run.id < before) if before is not None else query
    history = db.execute(history_query.order_by(run.id.desc()).limit(31)).mappings().all()
    ocr = {}
    if before is None:
        latest_revisions = select(func.max(AnnouncementRevision.id)).group_by(AnnouncementRevision.announcement_id)
        ocr_state = func.coalesce(AnnouncementRevision.ocr_status, "pending")
        ocr = dict(db.execute(select(ocr_state, func.count()).select_from(AnnouncementRevision)
            .join(Announcement).where(
                Announcement.source_key.like("%-cn-bili"),
                AnnouncementRevision.content_kind == "official_media",
                AnnouncementRevision.id.in_(latest_revisions),
            ).group_by(ocr_state)).all())
    return {
        "missing_reservations": missing_reservations(db) if before is None else [],
        "runs": [describe(row) for row in history[:30]],
        "next_before": history[29]["id"] if len(history) > 30 else None,
        "recent_successes": [row for row in current_results if row["status"] == "succeeded"],
        "alerts": [row for row in current_results if row["status"] != "succeeded"],
        "paused_sources": sorted(paused),
        "launch_discovery": describe(discovery) if discovery else None,
        "launch_leads": recent_launch_leads(db) if before is None else [],
        "bilibili_ocr": ocr,
        "coverage_gaps": coverage_gaps(db),
    }


def describe(row):
    return {**row, "error_message": error_message(row["error_code"])}
