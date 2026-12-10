from sqlalchemy import select

from apps.api.models import EventRevision


def record(db, event, evidence_id, *, active, replace_primary=True, excerpt=None):
    event.active = active
    if replace_primary:
        event.evidence_id = evidence_id
    db.flush()
    new_excerpt = event.evidence_excerpt if excerpt is None else excerpt
    latest = db.scalar(
        select(EventRevision)
        .where(EventRevision.event_id == event.id)
        .order_by(EventRevision.id.desc())
        .limit(1)
    )
    if (
        latest is not None
        and latest.evidence_id == evidence_id
        and (latest.active, latest.kind, latest.starts_on, latest.ends_on, latest.starts_at, latest.ends_at)
        == (active, event.kind, event.starts_on, event.ends_on, event.starts_at, event.ends_at)
    ):
        latest.title = event.title
        latest.evidence_excerpt = new_excerpt
        return
    db.add(EventRevision(
        event_id=event.id, evidence_id=evidence_id, active=active,
        title=event.title, kind=event.kind, starts_on=event.starts_on, ends_on=event.ends_on,
        starts_at=event.starts_at, ends_at=event.ends_at,
        evidence_excerpt=new_excerpt,
    ))
