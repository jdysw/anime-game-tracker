"""Read-only checks for scheduled feeds and published event consistency."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apps.api.models import CollectionRun, Event
from workers.collection_config import paused_collection_sources
from workers.collector_registry import GROUPS


def quality_issues(db: Session, now: datetime):
    paused = paused_collection_sources()
    latest = dict(db.execute(
        select(CollectionRun.source_key, func.max(CollectionRun.finished_at))
        .where(CollectionRun.status == "succeeded").group_by(CollectionRun.source_key)
    ).all())
    issues = []
    for group in GROUPS:
        interval = group.interval()
        if interval <= 0:
            continue
        for source in group.sources:
            key = source["source_key"]
            if key in paused:
                continue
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
    invalid = db.scalar(select(func.count()).select_from(Event).where(
        Event.active.is_(True), (Event.ends_on < Event.starts_on) | (
            (Event.ends_on == Event.starts_on) & (Event.ends_at < Event.starts_at)
        ),
    ))
    if invalid:
        issues.append(("events", f"invalid_range:{invalid}"))
    return issues
