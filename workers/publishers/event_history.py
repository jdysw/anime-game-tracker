from apps.api.models import EventRevision


def record(db, event, evidence_id, *, active):
    event.active = active
    event.evidence_id = evidence_id
    db.flush()
    db.add(EventRevision(
        event_id=event.id, evidence_id=evidence_id, active=active,
        title=event.title, kind=event.kind, starts_on=event.starts_on, ends_on=event.ends_on,
        starts_at=event.starts_at, ends_at=event.ends_at, evidence_excerpt=event.evidence_excerpt,
    ))
