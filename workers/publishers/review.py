import re
from datetime import datetime, timezone
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, model_validator
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from apps.api.game_identity import actual_game_name
from apps.api.models import (
    Announcement,
    AnnouncementRevision,
    Event,
    EventProposalBatch,
    EventProposalReview,
    EventRevision,
    Source,
)
from apps.api.title_normalization import normalize_event_title, validate_event_title
from workers.processors.proposals import (
    LocalDateTime,
    Proposals,
    announcement_reference_day,
)
from workers.publishers.candidate_policy import (
    CandidateChanged,
    event_state,
    fingerprint,
    manual_decisions,
    rejected_subject,
)
from workers.publishers.event_history import record
from workers.publishers.event_matching import (
    game_event_rows,
    match_r1999_activity,
    possible_duplicates,
    r1999_priority,
    same_schedule,
)

Kind = Literal["launch", "version", "activity", "livestream"]
WITHHELD = "withheld"


class ReviewedSchedule(BaseModel):
    start: LocalDateTime
    end: LocalDateTime | None = None


class ReviewRequest(BaseModel):
    status: Literal["approved", "rejected", "withheld"]
    reviewer: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
    event_id: int | None = Field(default=None, gt=0)
    link_event_id: int | None = Field(default=None, gt=0)
    distinct: bool = False
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)] | None = None
    kind: Kind | None = None
    schedule: ReviewedSchedule | None = None

    @model_validator(mode="after")
    def check_review_action(self):
        publication = self.event_id or self.link_event_id or self.distinct or self.title or self.kind or self.schedule
        if self.status != "approved" and (not self.reason or publication):
            raise ValueError("不发布候选需要说明原因，且不能指定发布参数")
        if self.link_event_id and (self.event_id or self.title or self.distinct):
            raise ValueError("关联来源不能同时更新现有日程或新建独立事件")
        if self.distinct and (self.event_id or not self.reason):
            raise ValueError("确认独立事件时需要说明原因")
        return self


def review_candidate(engine, batch_id, candidate_number, review: ReviewRequest, *, match_r1999=False,
                     expected=None, automatic=False, reason_code=None, outcomes=None, manual=None):
    request = review.model_dump(mode="json")
    with Session(engine) as db, db.begin():
        if engine.dialect.name == "sqlite":
            db.execute(text("BEGIN IMMEDIATE"))
        if manual is not None:
            revision_id, card = manual
            batch = EventProposalBatch(
                announcement_revision_id=revision_id, extractor="manual-card", model=fingerprint(card),
                candidates=[card], created_at=datetime.now(timezone.utc).isoformat(),
            )
        else:
            batch = db.get(EventProposalBatch, batch_id)
        if batch is None or candidate_number < 1 or (not expected and candidate_number > len(batch.candidates)):
            raise ValueError("批次或候选编号不存在")
        revision = db.get(AnnouncementRevision, batch.announcement_revision_id)
        if revision is None:
            raise ValueError("公告快照不存在")
        announcement = db.get(Announcement, revision.announcement_id)
        source = db.get(Source, announcement.source_key)
        if engine.dialect.name == "postgresql":
            # Serializes the duplicate check across source rows for one game and region.
            lock_key = f"tracker:review:{source.region}:{actual_game_name(source, revision) or source.game}"
            db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(lock_key, 0))))
        # PostgreSQL ingestion and review acquire the same source lock before checking revisions.
        db.execute(select(Source.key).where(Source.key == announcement.source_key).with_for_update()).one()
        if manual is not None:
            previous_batch = db.scalar(select(EventProposalBatch).filter_by(
                announcement_revision_id=revision.id, extractor=batch.extractor, model=batch.model,
            ))
            if previous_batch is None:
                db.add(batch)
                db.flush()
            else:
                batch = previous_batch
            batch_id = batch.id
        batch = db.scalar(select(EventProposalBatch).filter_by(id=batch_id)
                          .with_for_update().execution_options(populate_existing=True))
        if candidate_number > len(batch.candidates) or (
            expected is not None and fingerprint(batch.candidates[candidate_number - 1]) != expected
        ):
            raise CandidateChanged("候选已变化，请刷新后重新审核")
        existing = db.scalar(select(EventProposalReview).filter_by(
            batch_id=batch_id, candidate_index=candidate_number,
        ))
        if existing is not None:
            previous = {k: v for k, v in existing.request.items() if k != "audit"}
            if {"link_event_id": None, "distinct": False, "schedule": None, **previous} == request:
                if outcomes is not None:
                    outcomes["replayed"] += 1
                return existing.id, existing.event_id
            if existing.status != WITHHELD or review.status == WITHHELD:
                raise ValueError("此候选已有审核决定")
        latest_id = db.scalar(select(AnnouncementRevision.id).filter_by(
            announcement_id=announcement.id,
        ).order_by(AnnouncementRevision.id.desc()).limit(1))
        if revision.id != latest_id:
            raise ValueError("公告已修订，请审核最新快照")

        audit = {"automatic": automatic}
        if reason_code:
            audit["reason_code"] = reason_code
        event = None
        linked_revision_id = None
        linked_excerpt = None
        if review.status == "approved":
            candidate = {**batch.candidates[candidate_number - 1]}
            if automatic and rejected_subject(manual_decisions(db, announcement.id), candidate):
                raise ValueError("该日程曾被驳回，请人工复核")
            for key in ("start", "end"):
                point = candidate.get(key)
                if point and re.fullmatch(r"\d{2}:\d{2}:00", point.get("clock") or ""):
                    candidate[key] = {**point, "clock": point["clock"][:5]}
            if review.schedule is not None:
                candidate.update(review.schedule.model_dump())
            anchored_events = {}
            for key in ("start", "end"):
                point = candidate.get(key)
                anchor_id = point.get("anchored_event_id") if isinstance(point, dict) else None
                if anchor_id is not None:
                    rows = game_event_rows(db, source, revision, Event.id == anchor_id, Event.kind == "version")
                    if rows:
                        anchored_events[anchor_id] = rows[0][0].starts_on
            proposal = Proposals.model_validate(
                {"events": [candidate]},
                context={
                    "announcement_body": revision.body,
                    "announcement_title": revision.title,
                    "ocr_text": revision.ocr_text or "",
                    "anchored_events": anchored_events,
                    "reference_day": announcement_reference_day(revision.body, revision.observed_at),
                },
            ).events[0]
            if proposal.start is None:
                raise ValueError("候选缺少有证据的开始日期，无法发布")
            kind = review.kind or proposal.kind
            excerpts = [proposal.start.quote]
            if proposal.end and proposal.end.quote != proposal.start.quote:
                excerpts.append(proposal.end.quote)
            if (
                proposal.title_quote
                and proposal.title_quote != revision.title
                and proposal.title_quote != proposal.title
                and all(proposal.title_quote not in part for part in excerpts)
            ):
                excerpts.append(proposal.title_quote)
            excerpt = "\n".join(excerpts)
            link_id = review.link_event_id
            if match_r1999:
                match, exact = match_r1999_activity(
                    db, source, revision, proposal, single_schedule=len(batch.candidates) == 1,
                )
                if match:
                    event, matched_source, matched_evidence = match
                    priority = r1999_priority(source, revision)
                    current_priority = r1999_priority(matched_source, matched_evidence)
                    same_announcement = matched_evidence.announcement_id == announcement.id
                    if not exact and priority == current_priority and not same_announcement:
                        raise ValueError("同等来源给出的活动时间冲突，请复核公告")
                    complete = proposal.start.clock and proposal.end and proposal.end.clock
                    if not same_announcement and not (priority > current_priority and complete):
                        link_id = event.id
            if link_id:
                rows = game_event_rows(db, source, revision, Event.id == link_id)
                if not rows or rows[0][2].announcement_id == announcement.id:
                    raise ValueError("关联需要同一游戏和地区下另一篇公告的有效事件")
                event = rows[0][0]
                if event.kind != kind or (not match_r1999 and not same_schedule(event, proposal)):
                    raise ValueError("候选的类别或已知时间与现有事件不一致，请复核证据")
                linked_revision_id = db.scalar(select(EventRevision.id).filter_by(
                    event_id=event.id,
                ).order_by(EventRevision.id.desc()).limit(1))
                if linked_revision_id is None:
                    raise ValueError("现有事件缺少发布历史")
                linked_excerpt = excerpt
            elif review.event_id:
                event = db.get(Event, review.event_id)
                if event is None or event.announcement_id != announcement.id:
                    raise ValueError("只能更新同一公告下的日历事件")
            elif event is None:
                if not review.distinct and not match_r1999:
                    matches = possible_duplicates(db, source, revision, kind, proposal.start.day, proposal.start.clock)
                    if matches:
                        choices = "、".join(f"{item.id} {item.title}" for item in matches)
                        raise ValueError(f"发现可能重复的日程：{choices}。请选择关联、更新或确认独立")
                event = Event(announcement_id=announcement.id, event_key=f"review-{batch_id}-{candidate_number}")
                db.add(event)
            if event.id is not None:
                if db.scalar(select(EventProposalReview.id).filter_by(
                    event_id=event.id, announcement_revision_id=revision.id,
                )):
                    raise ValueError("此日历事件已由当前公告版本审核发布")

            if linked_revision_id is not None:
                audit["action"] = "linked"
            else:
                before = event_state(event) if event.id is not None else None
                raw_title = review.title or proposal.title
                game_name = actual_game_name(source, revision) or source.game
                normalized_title = normalize_event_title(game_name, kind, raw_title, excerpt=excerpt)
                title_errors = validate_event_title(game_name, kind, normalized_title, excerpt=excerpt)
                if title_errors:
                    raise ValueError("；".join(title_errors))
                event.title = normalized_title
                event.kind = kind
                event.starts_on, event.starts_at = proposal.start.day, proposal.start.clock
                event.ends_on, event.ends_at = (
                    (proposal.end.day, proposal.end.clock) if proposal.end else (None, None)
                )
                event.evidence_excerpt = excerpt
                after = event_state(event)
                audit["action"] = "created" if before is None else "unchanged" if before == after else "updated"
                audit["after"] = after
                if before:
                    audit["before"] = before
                record(db, event, revision.id, active=True)

        decision = existing or EventProposalReview(
            batch_id=batch_id, candidate_index=candidate_number, announcement_revision_id=revision.id,
        )
        decision.event_id = event.id if event else None
        decision.status = review.status
        decision.reviewer = review.reviewer
        decision.reviewed_at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        decision.request = {**request, "audit": audit}
        decision.linked_event_revision_id = linked_revision_id
        decision.linked_evidence_excerpt = linked_excerpt
        db.add(decision)
        db.flush()
        if outcomes is not None and "action" in audit:
            outcomes[audit["action"]] += 1
        return decision.id, decision.event_id
