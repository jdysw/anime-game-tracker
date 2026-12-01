import re
from datetime import datetime, timezone
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, model_validator
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from apps.api.models import Announcement, AnnouncementRevision, Event, EventProposalBatch, EventProposalReview, Source
from workers.processors.proposals import Proposals
from workers.publishers.event_history import record

Kind = Literal["launch", "version", "activity"]


class ReviewRequest(BaseModel):
    status: Literal["approved", "rejected"]
    reviewer: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
    event_id: int | None = Field(default=None, gt=0)
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)] | None = None
    kind: Kind | None = None

    @model_validator(mode="after")
    def check_rejection(self):
        if self.status == "rejected" and (not self.reason or self.event_id or self.title or self.kind):
            raise ValueError("拒绝候选需要说明原因，且不能指定发布参数")
        return self


def review_candidate(engine, batch_id, candidate_number, review: ReviewRequest):
    request = review.model_dump(mode="json")
    with Session(engine) as db, db.begin():
        if engine.dialect.name == "sqlite":
            db.execute(text("BEGIN IMMEDIATE"))
        batch = db.get(EventProposalBatch, batch_id)
        if batch is None or not 1 <= candidate_number <= len(batch.candidates):
            raise ValueError("批次或候选编号不存在")
        revision = db.get(AnnouncementRevision, batch.announcement_revision_id)
        announcement = db.get(Announcement, revision.announcement_id)
        # PostgreSQL ingestion and review acquire the same source lock before checking revisions.
        db.execute(select(Source.key).where(Source.key == announcement.source_key).with_for_update()).one()
        existing = db.scalar(select(EventProposalReview).filter_by(
            batch_id=batch_id, candidate_index=candidate_number,
        ))
        if existing is not None:
            if existing.request != request:
                raise ValueError("此候选已有审核决定")
            return existing.id, existing.event_id
        latest_id = db.scalar(select(AnnouncementRevision.id).filter_by(
            announcement_id=announcement.id,
        ).order_by(AnnouncementRevision.id.desc()).limit(1))
        if revision.id != latest_id:
            raise ValueError("公告已修订，请审核最新快照")

        event = None
        if review.status == "approved":
            candidate = {**batch.candidates[candidate_number - 1]}
            for key in ("start", "end"):
                point = candidate.get(key)
                if point and re.fullmatch(r"\d{2}:\d{2}:00", point.get("clock") or ""):
                    candidate[key] = {**point, "clock": point["clock"][:5]}
            proposal = Proposals.model_validate(
                {"events": [candidate]},
                context={"announcement_body": revision.body, "announcement_title": revision.title},
            ).events[0]
            if proposal.start is None:
                raise ValueError("候选缺少有证据的开始日期，无法发布")
            if review.event_id is None:
                event = Event(announcement_id=announcement.id, event_key=f"review-{batch_id}-{candidate_number}")
                db.add(event)
            else:
                event = db.get(Event, review.event_id)
                if event is None or event.announcement_id != announcement.id:
                    raise ValueError("只能更新同一公告下的日历事件")
                if db.scalar(select(EventProposalReview.id).filter_by(
                    event_id=event.id, announcement_revision_id=revision.id,
                )):
                    raise ValueError("此日历事件已由当前公告版本审核发布")

            event.title = review.title or proposal.title
            event.kind = review.kind or proposal.kind
            event.starts_on, event.starts_at = proposal.start.day, proposal.start.clock
            event.ends_on, event.ends_at = (
                (proposal.end.day, proposal.end.clock) if proposal.end else (None, None)
            )
            excerpts = [proposal.start.quote]
            if proposal.end and proposal.end.quote != proposal.start.quote:
                excerpts.append(proposal.end.quote)
            event.evidence_excerpt = "\n".join(excerpts)
            record(db, event, revision.id, active=True)

        decision = EventProposalReview(
            batch_id=batch_id, candidate_index=candidate_number, announcement_revision_id=revision.id,
            event_id=event.id if event else None, status=review.status, reviewer=review.reviewer,
            reviewed_at=datetime.now(timezone.utc).isoformat(timespec="microseconds"), request=request,
        )
        db.add(decision)
        db.flush()
        return decision.id, decision.event_id
