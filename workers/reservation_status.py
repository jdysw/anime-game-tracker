"""Only successful account snapshots count towards reservation disappearance."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select

from apps.api.models import Announcement, CollectionRun, Event, EventRevision, Source
from workers.publishers.event_history import record

SOURCE = "bilibili-cn-livestreams"
WITHDRAWN = "直播预约撤回核验："


def missing_reservations(db, now=None):
    now = now or datetime.now(ZoneInfo("Asia/Shanghai"))
    rows = db.execute(select(Event, Announcement).join(Announcement).where(
        Announcement.source_key == SOURCE, Event.active.is_(True), Event.kind == "livestream",
        Event.starts_on >= now.date(),
    )).all()
    if not rows:
        return []
    snapshots = db.execute(select(CollectionRun.started_at, CollectionRun.counts).where(
        CollectionRun.source_key == SOURCE, CollectionRun.status.in_(("succeeded", "partial")),
        CollectionRun.trigger == "scheduled",
    ).order_by(CollectionRun.id.desc()).limit(48)).all()
    pending = []
    for event, announcement in rows:
        uid = announcement.external_id.partition("-")[0]
        if not uid.isdecimal():
            continue
        if event.starts_on == now.date() and (event.starts_at or "00:00") <= now.strftime("%H:%M"):
            continue
        checks = [datetime.fromisoformat(started) for started, counts in snapshots
                  if started > announcement.observed_at and
                  (counts or {}).get("components", {}).get(uid) == "ok"]
        if len(checks) < 3 or checks[0] - checks[-1] < timedelta(hours=1):
            continue
        pending.append({"id": event.id, "title": event.title, "day": event.starts_on.isoformat(),
                        "uid": uid, "checks": len(checks), "observed_at": announcement.observed_at})
    return pending


def withdraw_reservation(db, event_id, observed_at, operator):
    # Serialize confirmation with ingestion, then recheck the exact snapshot shown to the operator.
    db.scalar(select(Source).where(Source.key == SOURCE).with_for_update())
    event = db.scalar(select(Event).where(Event.id == event_id).with_for_update())
    if not event or not any(row["id"] == event_id and row["observed_at"] == observed_at
                            for row in missing_reservations(db)):
        raise ValueError("预约状态已变化，请刷新后核对")
    record(db, event, event.evidence_id, active=False, excerpt=WITHDRAWN + operator)


def restore_reservation(db, announcement, revision):
    # An identical booking may reappear without creating another announcement revision.
    event = db.scalar(select(Event).where(Event.announcement_id == announcement.id,
                                          Event.kind == "livestream", Event.active.is_(False),
                                          Event.evidence_id == revision.id))
    if event:
        last = db.scalar(select(EventRevision).where(EventRevision.event_id == event.id)
                         .order_by(EventRevision.id.desc()).limit(1))
        if last and not last.active and (last.evidence_excerpt or "").startswith(WITHDRAWN):
            record(db, event, revision.id, active=True)
