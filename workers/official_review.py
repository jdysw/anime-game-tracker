from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from apps.api.models import Announcement, AnnouncementRevision, EventProposalBatch, EventProposalReview
from workers.publishers.review import ReviewRequest, review_candidate
from workers.publishers.review_view import current_revisions


def review_official_source(engine, source_key, extractor, reviewer, extract):
    with Session(engine) as db:
        revisions = db.scalars(current_revisions().join(Announcement).where(
            Announcement.source_key == source_key,
        ).order_by(AnnouncementRevision.id)).all()
    result = {"published": 0, "needs_review": 0}
    insert = sqlite_insert if engine.dialect.name == "sqlite" else pg_insert
    for revision in revisions:
        keys = {"announcement_revision_id": revision.id, "extractor": extractor, "model": "official-structure"}
        candidates = extract(revision.title, revision.body)
        if not candidates:
            continue
        with Session(engine) as db, db.begin():
            db.execute(insert(EventProposalBatch).values(
                **keys, candidates=candidates, created_at=datetime.now(timezone.utc).isoformat(timespec="microseconds"),
            ).on_conflict_do_nothing(index_elements=list(keys)))
            batch_id = db.scalar(select(EventProposalBatch.id).filter_by(**keys))
            if db.scalar(select(EventProposalReview.id).filter_by(batch_id=batch_id, candidate_index=1)):
                continue
            prior = db.scalar(select(EventProposalReview.event_id).join(EventProposalBatch).join(
                AnnouncementRevision, EventProposalBatch.announcement_revision_id == AnnouncementRevision.id,
            ).where(
                EventProposalBatch.extractor == extractor,
                AnnouncementRevision.announcement_id == revision.announcement_id,
                EventProposalReview.status == "approved",
                EventProposalReview.linked_event_revision_id.is_(None),
            ).order_by(EventProposalReview.id.desc()).limit(1))
        if not candidates[0]["start"]:
            result["needs_review"] += 1
            continue
        try:
            review_candidate(engine, batch_id, 1, ReviewRequest(
                status="approved", reviewer=reviewer, event_id=prior, reason="已核对官网北京时间证据",
            ))
        except ValueError:
            result["needs_review"] += 1
        else:
            result["published"] += 1
    return result
