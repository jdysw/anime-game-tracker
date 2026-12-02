import re
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from apps.api.db import make_engine
from apps.api.models import Announcement, AnnouncementRevision, Event, EventProposalBatch, EventProposalReview
from workers.processors.proposals import Proposals, ground_proposals
from workers.publishers.review import ReviewRequest, review_candidate
from workers.publishers.review_view import current_revisions

POLICY = "arknights-official-v1"
OPERATOR = "自动审核 · 明日方舟"
DAY = r"(?:(\d{4})年)?(\d{1,2})月(\d{1,2})日"
TIME = r"([01]?\d|2[0-3]):([0-5]\d)"
WINDOW = re.compile(rf"^{DAY}\s*{TIME}\s*(?:~|～|-|—|至)\s*(?:{DAY}\s*)?{TIME}(?:\s*期间)?$")
FOOTER = re.compile(rf"^{DAY}$")


def published_date(lines):
    for index in range(len(lines) - 1, 0, -1):
        match = FOOTER.fullmatch(lines[index])
        if match and match[1] and "运营组" in lines[index - 1]:
            return date(*map(int, match.groups()))
    return None


def point(year, month, day, hour, minute, quote, reference):
    if year:
        value = date(int(year), int(month), int(day))
    else:
        if reference is None:
            raise ValueError("缺少公告署名年份")
        # A dated notice anchors an otherwise yearless month/day, including New Year.
        options = []
        for candidate in (reference.year - 1, reference.year, reference.year + 1):
            try:
                options.append(date(candidate, int(month), int(day)))
            except ValueError:
                continue
        value = min(options, key=lambda option: abs(option - reference))
        if not reference - timedelta(days=1) <= value <= reference + timedelta(days=90):
            raise ValueError("日期与公告署名相隔过远")
    return {"day": value, "clock": f"{int(hour):02d}:{minute}", "year_inferred": not bool(year), "quote": quote}


def official_candidates(title, body):
    lines = body.splitlines()
    kind, windows = None, []
    if "结束公告" in title:
        return []
    if any(marker in title for marker in ("停机维护公告", "闪断更新公告")):
        kind = "version"
        windows = [lines[index + 1] for index, line in enumerate(lines[:-1])
                   if line.rstrip("：:") in ("维护时间", "闪断更新时间", "停机维护时间")]
    elif title.startswith("[活动预告]") and "SideStory" in title:
        kind = "activity"
        name = re.search(r"「([^」]+)」", title)
        if name and lines and name[0] in lines[0] and len(lines) > 1:
            if lines[1].startswith("活动时间："):
                windows = [lines[1].removeprefix("活动时间：")]
    elif ("制作组通讯" in title and "限时活动" in body) or "限时活动" in title:
        kind = "activity"
    elif "版本更新" in title or "延期" in title:
        kind = "version"
    elif any(marker in title for marker in ("公测开启", "正式开服")):
        kind = "launch"
    if kind is None:
        return []

    entry = {"title": title, "title_quote": title, "kind": kind, "start": None, "end": None,
             "automation_note": "未找到可以直接核实的完整主日程，请对照公告。"}
    try:
        if len(windows) != 1 or re.search(r"延期至|时间调整为|取消(?:本次|该)活动", body):
            return [entry]
        quote = windows[0]
        match = WINDOW.fullmatch(quote)
        if match is None:
            return [entry]
        year, month, day, hour, minute, end_year, end_month, end_day, end_hour, end_minute = match.groups()
        if kind == "activity" and end_month is None:
            return [entry]
        reference = published_date(lines)
        start = point(year, month, day, hour, minute, quote, reference)
        end = point(end_year if end_month else year, end_month or month, end_day or day,
                    end_hour, end_minute, quote, reference)
        if end["day"] - start["day"] > timedelta(days=90):
            return [entry]
        candidate = {**entry, "start": start, "end": end}
        return ground_proposals(Proposals.model_validate({"events": [candidate]}), body, title)
    except ValueError:
        return [entry]


def run_auto_review(engine):
    with Session(engine) as db:
        revisions = db.scalars(current_revisions().join(Announcement).where(
            Announcement.source_key == "arknights-cn",
        ).order_by(AnnouncementRevision.id)).all()
    result = {"published": 0, "needs_review": 0, "ignored": 0, "duplicates_closed": 0}
    insert = sqlite_insert if engine.dialect.name == "sqlite" else pg_insert
    for revision in revisions:
        keys = {"announcement_revision_id": revision.id, "extractor": POLICY, "model": "official-structure"}
        candidates = official_candidates(revision.title, revision.body)
        with Session(engine) as db, db.begin():
            db.execute(insert(EventProposalBatch).values(
                **keys, candidates=candidates, created_at=datetime.now(timezone.utc).isoformat(timespec="microseconds"),
            ).on_conflict_do_nothing(index_elements=list(keys)))
            batch_id = db.scalar(select(EventProposalBatch.id).filter_by(**keys))
            existing = db.scalar(select(EventProposalReview).filter_by(batch_id=batch_id, candidate_index=1))
            existing_status = existing.status if existing else None
            prior = db.scalar(select(EventProposalReview.event_id).join(EventProposalBatch).join(
                AnnouncementRevision, EventProposalBatch.announcement_revision_id == AnnouncementRevision.id,
            ).where(
                AnnouncementRevision.announcement_id == revision.announcement_id,
                EventProposalBatch.extractor == POLICY,
                EventProposalReview.status == "approved",
                EventProposalReview.event_id.is_not(None),
                EventProposalReview.linked_event_revision_id.is_(None),
            ).order_by(EventProposalReview.id.desc()).limit(1))
        if existing_status:
            if existing_status == "approved" and candidates and candidates[0]["start"]:
                result["duplicates_closed"] += close_duplicate_candidates(engine, revision.id, candidates[0])
        elif not candidates:
            result["ignored"] += 1
        elif not candidates[0]["start"]:
            result["needs_review"] += 1
        else:
            try:
                primary = candidates[0]
                if already_published(engine, revision.id, primary):
                    review_candidate(engine, batch_id, 1, ReviewRequest(
                        status="rejected", reviewer=OPERATOR, reason="同一公告和时段已发布",
                    ))
                    result["duplicates_closed"] += 1
                    result["duplicates_closed"] += close_duplicate_candidates(engine, revision.id, primary)
                    continue
                review_candidate(engine, batch_id, 1, ReviewRequest(
                    status="approved", reviewer=OPERATOR, event_id=prior, reason="已核对官网主日程及起止证据",
                ))
            except ValueError:
                result["needs_review"] += 1
            else:
                result["published"] += 1
                result["duplicates_closed"] += close_duplicate_candidates(engine, revision.id, candidates[0])
    return result


def already_published(engine, revision_id, primary):
    start, end = primary["start"], primary["end"]
    with Session(engine) as db:
        return db.scalar(select(Event.id).filter_by(
            evidence_id=revision_id, active=True, title=primary["title"], kind=primary["kind"],
            starts_on=date.fromisoformat(start["day"]), starts_at=start["clock"],
            ends_on=date.fromisoformat(end["day"]), ends_at=end["clock"],
        ).limit(1)) is not None


def close_duplicate_candidates(engine, revision_id, primary):
    with Session(engine) as db:
        batches = db.scalars(select(EventProposalBatch).where(
            EventProposalBatch.announcement_revision_id == revision_id, EventProposalBatch.extractor != POLICY,
        )).all()
        completed = {(row.batch_id, row.candidate_index) for row in db.scalars(
            select(EventProposalReview).where(EventProposalReview.announcement_revision_id == revision_id)
        )}
    name = re.search(r"「[^」]+」", primary["title"])
    closed = 0
    for batch in batches:
        for number, item in enumerate(batch.candidates, 1):
            same_name = item["title"] == primary["title"] or (name and name[0] in item["title"])
            if (batch.id, number) in completed or not same_name or item["kind"] != primary["kind"]:
                continue
            if not all(item.get(key) and item[key]["day"] == primary[key]["day"]
                       and (item[key].get("clock") or "")[:5] == primary[key]["clock"]
                       for key in ("start", "end")):
                continue
            try:
                review_candidate(engine, batch.id, number, ReviewRequest(
                    status="rejected", reviewer=OPERATOR, reason="与已自动发布的官网主日程重复",
                ))
            except ValueError:
                continue
            closed += 1
    return closed


if __name__ == "__main__":
    engine = make_engine()
    try:
        print(run_auto_review(engine))
    finally:
        engine.dispose()
