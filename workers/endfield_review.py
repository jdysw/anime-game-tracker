import re
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from apps.api.models import Announcement, AnnouncementRevision, EventProposalBatch, EventProposalReview
from workers.processors.proposals import Proposals, ground_proposals
from workers.publishers.review import ReviewRequest, review_candidate
from workers.publishers.review_view import current_revisions

EXTRACTOR = "endfield-official-v1"
DAY_TIME = r"(\d{4})/(\d{1,2})/(\d{1,2})\s+((?:[01]\d|2[0-3]):[0-5]\d)"
WINDOW = re.compile(rf"^{DAY_TIME}\s*(?:-|~|至)\s*{DAY_TIME}\s*[（(]UTC\s*\+\s*8[）)]$")
REVIEWER = "自动审核 · 终末地"


def endfield_candidates(title, body):
    lines = body.splitlines()
    if "版本更新说明" in title:
        kind = "version"
        windows = [lines[index + 1] for index, line in enumerate(lines[:-1])
                   if line.lstrip("■ ").rstrip("：:") == "更新维护时间"]
    elif "特许寻访说明" in title:
        kind = "activity"
        windows = [line.lstrip("· ").removeprefix("开放时间：") for line in lines
                   if line.lstrip("· ").startswith("开放时间：")]
    else:
        return []
    entry = {
        "kind": kind, "title": title, "title_quote": title, "start": None, "end": None,
        "automation_note": "公告未给出可直接核对的完整北京时间区间。",
    }
    if len(windows) != 1 or re.search(r"延期至|时间调整为|取消(?:本次|该)活动", body):
        return [entry]
    quote = windows[0]
    match = WINDOW.fullmatch(quote)
    if not match:
        return [entry]
    try:
        def point(fields):
            year, month, day, clock = fields
            return {"day": date(int(year), int(month), int(day)), "clock": clock,
                    "year_inferred": False, "quote": quote}

        start, end = point(match.groups()[:4]), point(match.groups()[4:])
        if end["day"] - start["day"] > timedelta(days=120):
            return [entry]
        data = {"kind": kind, "title": title, "title_quote": title, "start": start, "end": end}
        return ground_proposals(Proposals.model_validate({"events": [data]}), body, title)
    except ValueError:
        return [entry]


def run_endfield_review(engine):
    with Session(engine) as db:
        revisions = db.scalars(current_revisions().join(Announcement).where(
            Announcement.source_key == "endfield-cn",
        ).order_by(AnnouncementRevision.id)).all()
    result = {"published": 0, "needs_review": 0}
    insert = sqlite_insert if engine.dialect.name == "sqlite" else pg_insert
    for revision in revisions:
        candidates = endfield_candidates(revision.title, revision.body)
        if not candidates:
            continue
        keys = {"announcement_revision_id": revision.id, "extractor": EXTRACTOR, "model": "official-structure"}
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
                EventProposalBatch.extractor == EXTRACTOR,
                AnnouncementRevision.announcement_id == revision.announcement_id,
                EventProposalReview.status == "approved",
                EventProposalReview.linked_event_revision_id.is_(None),
            ).order_by(EventProposalReview.id.desc()).limit(1))
        if not candidates[0]["start"]:
            result["needs_review"] += 1
            continue
        try:
            review_candidate(engine, batch_id, 1, ReviewRequest(
                status="approved", reviewer=REVIEWER, event_id=prior, reason="已核对官网北京时间起止证据",
            ))
        except ValueError:
            result["needs_review"] += 1
        else:
            result["published"] += 1
    return result
