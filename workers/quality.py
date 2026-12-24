"""Read-only checks for scheduled feeds and published event consistency."""
from datetime import datetime, timedelta, timezone
from statistics import median

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from apps.api.models import (
    Announcement,
    AnnouncementRevision,
    CollectionRun,
    Event,
    EventProposalBatch,
    EventProposalReview,
)
from apps.api.time_utils import format_utc_iso
from workers.collection_config import paused_collection_sources
from workers.collector_registry import GROUPS
from workers.publishers.candidate_policy import subject


def quality_issues(db: Session, now: datetime):
    paused = paused_collection_sources()
    latest = dict(db.execute(
        select(CollectionRun.source_key, func.max(CollectionRun.finished_at))
        .where(CollectionRun.status == "succeeded").group_by(CollectionRun.source_key)
    ).all())
    latest_ids = select(func.max(CollectionRun.id)).where(
        CollectionRun.status.in_(("succeeded", "partial", "stale", "failed", "interrupted"))
    ).group_by(CollectionRun.source_key)
    results = {run.source_key: run for run in db.scalars(
        select(CollectionRun).where(CollectionRun.id.in_(latest_ids))
    )}
    issues = []
    for group in GROUPS:
        interval = group.interval()
        if interval <= 0:
            continue
        for source in group.sources:
            key = source["source_key"]
            if key in paused:
                continue
            run = results.get(key)
            if run and run.status != "succeeded":
                issues.append((key, run.error_code or run.status))
                for component, state in ((run.counts or {}).get("components") or {}).items():
                    if state != "ok":
                        issues.append((f"{key}/{component}", state))
            if (run and "parsed" in (run.counts or {}) and
                    source.get("collector") not in {"bilibili_livestreams", "gacha_core"}):
                # Compare healthy rolling lists only. Reservation feeds can legitimately be empty.
                recent = db.scalars(select(CollectionRun.counts).where(
                    CollectionRun.source_key == key, CollectionRun.status.in_(("succeeded", "partial")),
                    CollectionRun.trigger == "scheduled",
                ).order_by(CollectionRun.id.desc()).limit(15))
                samples = [row["parsed"] for row in recent if row and "parsed" in row]
                if len(samples) >= 3 and not any(samples[:3]):
                    issues.append((key, "empty_results"))
                elif len(samples) >= 9 and max(samples[:3]) < median(samples[3:]) * 0.25:
                    issues.append((key, "parse_volume_drop"))
            if key not in latest or not latest[key]:
                issues.append((key, "no_success"))
                continue
            try:
                finished = datetime.fromisoformat(latest[key])
                if finished.tzinfo is None:
                    finished = finished.replace(tzinfo=timezone.utc)
            except ValueError:
                issues.append((key, "invalid_timestamp"))
                continue
            if now - finished > timedelta(seconds=max(3 * interval, 1800)):
                issues.append((key, "stale"))
    # Check only current revisions. Older superseded posters are not actionable.
    current = select(Announcement.latest_revision_id).where(Announcement.latest_revision_id.is_not(None))
    slow_ocr = db.scalar(select(func.count()).select_from(AnnouncementRevision).join(
        Announcement, Announcement.latest_revision_id == AnnouncementRevision.id,
    ).where(
        AnnouncementRevision.content_kind == "official_media",
        AnnouncementRevision.observed_at < format_utc_iso(now - timedelta(hours=6)),
        AnnouncementRevision.ocr_status.is_(None) |
        AnnouncementRevision.ocr_status.in_(("queued", "retry", "failed")),
    ))
    if slow_ocr:
        issues.append(("ocr", f"over_6h:{slow_ocr}"))
    reviewed = select(func.count()).where(
        EventProposalReview.batch_id == EventProposalBatch.id
    ).correlate(EventProposalBatch).scalar_subquery()
    size = func.json_array_length(EventProposalBatch.candidates)
    backlog = db.scalar(select(func.count()).select_from(EventProposalBatch).where(
        EventProposalBatch.announcement_revision_id.in_(current),
        EventProposalBatch.created_at < format_utc_iso(now - timedelta(hours=24)),
        size > reviewed,
    ))
    if backlog:
        issues.append(("review", f"over_24h:{backlog}"))
    invalid = db.scalar(select(func.count()).select_from(Event).where(
        Event.active.is_(True), (Event.ends_on < Event.starts_on) | (
            (Event.ends_on == Event.starts_on) & (Event.ends_at < Event.starts_at)
        ),
    ))
    if invalid:
        issues.append(("events", f"invalid_range:{invalid}"))
    duplicates = select(Event.announcement_id).where(Event.active.is_(True)).group_by(
        Event.announcement_id, Event.kind, Event.title, Event.starts_on, Event.starts_at, Event.ends_on, Event.ends_at,
    ).having(func.count() > 1)
    groups = db.scalar(select(func.count()).select_from(duplicates.subquery()))
    if groups:
        issues.append(("events", f"duplicate_groups:{groups}"))
    # Compare only the same extractor after it has processed the newer snapshot.
    previous = aliased(EventProposalBatch)
    revised = db.execute(select(Event.id, previous.candidates, EventProposalReview.candidate_index,
                                EventProposalBatch.candidates)
        .select_from(Event)
        .join(EventProposalReview, (EventProposalReview.event_id == Event.id)
              & (EventProposalReview.announcement_revision_id == Event.evidence_id))
        .join(previous, previous.id == EventProposalReview.batch_id)
        .join(AnnouncementRevision, AnnouncementRevision.announcement_id == Event.announcement_id)
        .join(EventProposalBatch, EventProposalBatch.announcement_revision_id == AnnouncementRevision.id)
        .where(Event.active.is_(True), AnnouncementRevision.id.in_(current),
               AnnouncementRevision.id > Event.evidence_id,
               previous.extractor == EventProposalBatch.extractor,
               previous.model == "official-structure", EventProposalBatch.model.in_(("official-structure", "settled-trace-v1"))))
    missing = {}
    for event_id, candidates, index, latest_candidates in revised:
        present = any(subject(item) == subject(candidates[index - 1]) for item in latest_candidates)
        missing[event_id] = missing.get(event_id, True) and not present
    issues.extend(("events", f"verify_removed:{key}") for key, absent in missing.items() if absent)
    return issues
