from datetime import date

from sqlalchemy import and_, case, func, or_, select

from apps.api.models import (
    Announcement,
    AnnouncementRevision,
    Event,
    EventProposalBatch,
    EventProposalReview,
    Source,
)
from workers.publishers.candidate_policy import fingerprint
from workers.publishers.event_matching import possible_duplicates
from workers.publishers.review import WITHHELD


def current_revisions(*, include_unrecognized_media=False):
    latest = select(Announcement.latest_revision_id).where(Announcement.latest_revision_id.is_not(None))
    return select(AnnouncementRevision).where(
        AnnouncementRevision.id.in_(latest),
        or_(
            AnnouncementRevision.content_kind == "official_article",
            (AnnouncementRevision.content_kind == "official_media") if include_unrecognized_media else and_(
                AnnouncementRevision.content_kind == "official_media",
                AnnouncementRevision.ocr_text.is_not(None),
                AnnouncementRevision.ocr_text != "",
            ),
        ),
    )


def list_review_batches(db, *, pending, before, withheld=False, limit=20):
    review_counts = select(
        EventProposalReview.batch_id.label("batch_id"), func.count().label("reviewed"),
        func.sum(case((EventProposalReview.status == WITHHELD, 1), else_=0)).label("withheld"),
    ).group_by(EventProposalReview.batch_id).subquery()
    remaining = func.json_array_length(EventProposalBatch.candidates) - func.coalesce(review_counts.c.reviewed, 0)
    withheld_count = func.coalesce(review_counts.c.withheld, 0)
    current = AnnouncementRevision.id.in_(
        current_revisions(include_unrecognized_media=True).with_only_columns(AnnouncementRevision.id),
    )
    query = select(
        EventProposalBatch.id, AnnouncementRevision.title, Source.game, Source.name.label("source"),
        current.label("current"), remaining.label("remaining"), withheld_count.label("withheld"),
    ).select_from(EventProposalBatch).join(AnnouncementRevision).join(Announcement).join(Source).outerjoin(
        review_counts, EventProposalBatch.id == review_counts.c.batch_id,
    )
    if withheld:
        query = query.where(current, withheld_count > 0)
    elif pending:
        query = query.where(current, remaining > 0)
    if before is not None:
        query = query.where(EventProposalBatch.id < before)
    rows = db.execute(query.order_by(EventProposalBatch.id.desc()).limit(limit + 1)).mappings().all()
    return {
        "batches": [dict(row) for row in rows[:limit]],
        "next_before": rows[limit - 1]["id"] if len(rows) > limit else None,
    }


def batch_details(db, batch_id, *, include_body=False):
    batch = db.get(EventProposalBatch, batch_id)
    if batch is None:
        raise ValueError("候选批次不存在")
    revision = db.get(AnnouncementRevision, batch.announcement_revision_id)
    announcement = db.get(Announcement, revision.announcement_id)
    source = db.get(Source, announcement.source_key)
    current = db.scalar(current_revisions(include_unrecognized_media=source.key.endswith("-cn-bili")).where(
        AnnouncementRevision.id == revision.id,
    )) is not None
    decisions = {row.candidate_index: row for row in db.scalars(
        select(EventProposalReview).filter_by(batch_id=batch.id),
    )}
    return {
        "batch_id": batch.id, "revision_id": revision.id, "source_url": announcement.public_url(revision.url),
        "title": revision.title, "source": source.name, "game": source.game,
        "current": current, "model": batch.model, "content_kind": revision.content_kind,
        **({"body": revision.body, "ocr_text": revision.ocr_text, "ocr_status": revision.ocr_status}
           if include_body else {}),
        "candidates": [
            {**candidate, "number": number, "fingerprint": fingerprint(candidate),
             "review": review_summary(decisions.get(number), current),
             "possible_duplicates": duplicate_summary(db, source, revision, candidate)
             if current and (number not in decisions or decisions[number].status == WITHHELD) else []}
            for number, candidate in enumerate(batch.candidates, 1)
        ],
        "published_events": [
            event_summary(event) for event in db.scalars(select(Event).filter_by(
                announcement_id=announcement.id, active=True,
            ).order_by(Event.id))
        ],
    }


def event_summary(event):
    return {
        "id": event.id, "title": event.title, "kind": event.kind, "starts_on": event.starts_on.isoformat(),
        "starts_at": event.starts_at, "ends_on": event.ends_on.isoformat() if event.ends_on else None,
        "ends_at": event.ends_at,
    }


def review_summary(decision, current):
    if decision is None:
        return {"status": "pending" if current else "outdated"}
    prior = {key: decision.request.get(key) for key in
             ("original_batch_id", "original_number", "original_status", "original_event_id")}
    return {"audit": decision.request.get("audit"), "status": decision.status, "reviewer": decision.reviewer, "reviewed_at": decision.reviewed_at,
            "reason": decision.request["reason"], "event_id": decision.event_id,
            "linked": decision.linked_event_revision_id is not None,
            "schedule": decision.request.get("schedule"), **(prior if decision.status == "carried" else {})}


def duplicate_summary(db, source, revision, candidate):
    start = candidate.get("start")
    if start is None:
        return []
    clock = start.get("clock")
    return [event_summary(event) for event in possible_duplicates(
        db, source, revision, candidate["kind"], date.fromisoformat(start["day"]), clock[:5] if clock else None,
    )]
