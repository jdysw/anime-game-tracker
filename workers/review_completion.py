from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apps.api.models import (
    AnnouncementRevision,
    EventProposalBatch,
    EventProposalReview,
)
from workers.publishers.candidate_policy import fingerprint
from workers.publishers.review import WITHHELD, ReviewRequest, review_candidate
from workers.publishers.review_view import current_revisions


def _reason(extractor, candidate):
    if extractor == "media-ocr-v1":
        return "图片识别文本尚未提供可自动核验的游戏日程，保留原图及识别记录。"
    if not candidate.get("start"):
        return "未核实唯一的开始日期或活动范围，等待官方公告补充后自动复查。"
    return "日期已提取，但日程归属、来源规则或重复关系未通过自动校验。"


def complete_unreviewed(engine, *, limit=50):
    with Session(engine) as db:
        counts = select(EventProposalReview.batch_id, func.count().label("total")).group_by(
            EventProposalReview.batch_id,
        ).subquery()
        active = current_revisions(include_unrecognized_media=True).with_only_columns(AnnouncementRevision.id)
        batches = db.scalars(select(EventProposalBatch).outerjoin(counts, counts.c.batch_id == EventProposalBatch.id)
            .where(EventProposalBatch.announcement_revision_id.in_(active),
                   func.json_array_length(EventProposalBatch.candidates) > func.coalesce(counts.c.total, 0))
            .order_by(EventProposalBatch.id).limit(limit)).all()
        decided = set(db.execute(select(EventProposalReview.batch_id, EventProposalReview.candidate_index).where(
            EventProposalReview.batch_id.in_([batch.id for batch in batches]),
        )).tuples())
    result = 0
    for batch in batches:
        for number, candidate in enumerate(batch.candidates, 1):
            if (batch.id, number) in decided:
                continue
            try:
                review_candidate(engine, batch.id, number, ReviewRequest(
                    status=WITHHELD, reviewer="自动审核", reason=_reason(batch.extractor, candidate),
                ), expected=fingerprint(candidate), automatic=True)
            except ValueError:
                # The source may have been revised or the rules may have approved it concurrently.
                continue
            result += 1
    return {"withheld": result}
