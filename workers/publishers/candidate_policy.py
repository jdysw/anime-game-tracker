"""Stable business identity for decisions, exact content identity for submissions."""
import hashlib
import json
import unicodedata

from sqlalchemy import select

from apps.api.models import (
    AnnouncementRevision,
    Event,
    EventProposalBatch,
    EventProposalReview,
)


class CandidateChanged(ValueError):
    pass


def fingerprint(candidate):
    data = json.dumps(candidate, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(data.encode()).hexdigest()


def subject(candidate):
    title = unicodedata.normalize("NFKC", candidate["title"]).casefold()
    return candidate["kind"], " ".join(title.split())


def timing(candidate):
    def endpoint(point):
        if point:
            return str(point.get("day")), (point.get("clock") or "")[:5], point.get("anchored_event_id")
    return endpoint(candidate.get("start")), endpoint(candidate.get("end"))


def manual_decisions(db, announcement_id):
    """Use operator decisions across extractors, excluding automatic duplicate closures."""
    rows = db.execute(select(EventProposalReview, EventProposalBatch, Event.active)
        .join(EventProposalBatch, EventProposalReview.batch_id == EventProposalBatch.id)
        .join(AnnouncementRevision, EventProposalBatch.announcement_revision_id == AnnouncementRevision.id)
        .outerjoin(Event, EventProposalReview.event_id == Event.id)
        .where(AnnouncementRevision.announcement_id == announcement_id,
               EventProposalReview.status.in_(("rejected", "approved")))
        .order_by(EventProposalReview.reviewed_at, EventProposalReview.id))
    decisions = {}
    for review, batch, active in rows:
        audit = review.request.get("audit", {})
        if audit.get("automatic", review.reviewer.startswith("自动审核")):
            continue
        candidate = batch.candidates[review.candidate_index - 1]
        key = subject(candidate), timing(candidate)
        if review.status == "rejected" or active:
            decisions[key] = review, batch
        else:
            decisions.pop(key, None)
    return decisions


def rejected_subject(decisions, candidate):
    return any(key == subject(candidate) and review.status == "rejected"
               for (key, _), (review, _) in decisions.items())


def event_state(event):
    return {"title": event.title, "kind": event.kind, "starts_on": event.starts_on.isoformat(),
            "starts_at": event.starts_at, "ends_on": event.ends_on.isoformat() if event.ends_on else None,
            "ends_at": event.ends_at}
