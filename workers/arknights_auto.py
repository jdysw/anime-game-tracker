import re
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from apps.api.db import make_engine
from apps.api.models import (
    Announcement,
    AnnouncementRevision,
    Event,
    EventProposalBatch,
    EventProposalReview,
)
from workers.processors.proposals import Proposals, ground_proposals
from workers.publishers.candidate_policy import fingerprint
from workers.publishers.event_history import record
from workers.publishers.review import WITHHELD, ReviewRequest, review_candidate
from workers.publishers.review_view import current_revisions

POLICY = "arknights-official-v1"
SECTION_POLICY = "arknights-sections-v1"
OPERATOR = "自动审核 · 明日方舟"
DAY = r"(?:(\d{4})年)?(\d{1,2})月(\d{1,2})日"
TIME = r"([01]?\d|2[0-3]):([0-5]\d)"
WINDOW = re.compile(rf"^{DAY}\s*{TIME}\s*(?:~|～|-|—|至)\s*(?:{DAY}\s*)?{TIME}(?:\s*期间)?$")
STORY_WINDOW = re.compile(rf"{DAY}\s*{TIME}\s*(?:~|～|-|—|至)\s*{DAY}\s*{TIME}")
FOOTER = re.compile(rf"^{DAY}$")
SECTION = re.compile(r"^[一二三四五六七八九十]+、")
SECTION_TIME = re.compile(r"^(?:活动|开放|售卖|◆家具商店售卖)时间[：:]\s*(.+)$")
CANCEL = re.compile(r"延期至|时间调整为|取消(?:本次|该)活动|(?:本次|该)活动取消")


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
        if len(windows) != 1 or CANCEL.search(body):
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


def story_version_candidates(title, body):
    if "结束公告" in title or CANCEL.search(body):
        return []
    lines = body.splitlines()
    reference = published_date(lines)
    if reference is None:
        return []
    candidates = []
    for index, line in enumerate(lines):
        heading = SECTION.sub("", line)
        if heading == line:
            continue
        story = re.search(r"(SideStory|故事集|主题曲)\s*(?:EP\s*\d+\s*)?[「〖【]([^」〗】]+)[」〗】]", heading, re.I)
        if not story or not re.search(r"开放|开启", heading):
            continue
        label, name = story.groups()
        boundary = next((i for i in range(index + 1, len(lines)) if SECTION.match(lines[i])), len(lines))
        following = lines[index + 1:boundary]
        time_line = ""
        if label == "主题曲":
            time_line = next((x for x in following[:4] if x.startswith("活动说明：") and name in x
                              and STORY_WINDOW.search(x)), "")
        if not time_line:
            time_line = next((x for x in following if re.match(r"^(?:活动|关卡开放|开放)时间[：:]", x)), "")
        match = re.search(rf"{DAY}\s*{TIME}", time_line)
        if not match:
            continue
        period = STORY_WINDOW.match(time_line, match.start())
        quote = period[0] if period else match[0]
        try:
            start = point(*match.groups(), quote, reference)
            end = point(*period.groups()[5:], quote, start["day"]) if period else None
            ep = re.search(r"主题曲\s*(EP\s*\d+)", "\n".join([heading, *following[:4]]), re.I)
            subtype = label
            if label == "主题曲":
                subtype = f"主线 {ep[1].replace(' ', '')}" if ep else "主线"
            rerun = "（复刻）" if "复刻" in heading or "复刻" in title and name in title else ""
            row = {"kind": "version", "title": f"{subtype}「{name}」{rerun}",
                   "title_quote": heading, "start": start, "end": end}
            candidates.extend(ground_proposals(
                Proposals.model_validate({"events": [row]}), body, title, reference_day=reference,
            ))
        except ValueError:
            continue
    return candidates


def run_story_version_review(engine):
    from workers.official_review import review_official_source

    filled = 0
    with Session(engine) as db, db.begin():
        rows = db.execute(select(Event, AnnouncementRevision).select_from(Event)
            .join(Announcement, Event.announcement_id == Announcement.id)
            .join(AnnouncementRevision, Event.evidence_id == AnnouncementRevision.id)
            .where(Announcement.source_key == "arknights-cn", Event.kind == "version", Event.active.is_(True),
                   (Event.ends_on.is_(None) | Event.title.startswith("主线")),
                   select(EventProposalReview.id).join(EventProposalBatch).where(
                       EventProposalReview.event_id == Event.id,
                       EventProposalReview.reviewer == OPERATOR,
                       EventProposalBatch.extractor == "arknights-story-version-v1",
                   ).exists()).order_by(Event.id).with_for_update(of=Event))
        for event, revision in rows:
            if not event.title.startswith(("主线", "SideStory", "故事集")):
                continue
            matches = [row for row in story_version_candidates(revision.title, revision.body)
                       if row["title"] == event.title and row["start"]["day"] == event.starts_on.isoformat()
                       and row["start"]["clock"] == event.starts_at and row["end"]]
            if len(matches) != 1:
                continue
            end = matches[0]["end"]
            deadline = (date.fromisoformat(end["day"]), end["clock"])
            if (event.ends_on, event.ends_at) == deadline:
                continue
            event.ends_on, event.ends_at = deadline
            event.evidence_excerpt = end["quote"]
            record(db, event, revision.id, active=True)
            filled += 1
    result = review_official_source(
        engine, "arknights-cn", "arknights-story-version-v1", OPERATOR, story_version_candidates,
        skip_confirmed=True,
    )
    return {**result, "deadlines_updated": filled}


SIX_STAR_LINE = re.compile(r"^★{6}[：:]\s*([^\n]+)$")
FIVE_STAR_LINE = re.compile(r"^★{5}[：:]\s*([^\n]+)$")


def _arknights_banner_details(name, heading, section_lines):
    if "限时寻访" not in name:
        return name, heading
    six_line = next((line.strip() for line in section_lines if SIX_STAR_LINE.match(line.strip())), None)
    if not six_line:
        return name, heading
    raw_names = re.sub(r"[（(][^）)]*[）)]", "", SIX_STAR_LINE.match(six_line).group(1))
    names = list(dict.fromkeys(
        part.strip() for part in re.split(r"[/／、，,]", raw_names) if part.strip()
    ))
    if not names:
        return name, heading
    clean_name = re.sub(r"开启$", "", name).strip() or name
    merged_title = f"{clean_name} · {' / '.join(names)}"
    five_line = next((line.strip() for line in section_lines if FIVE_STAR_LINE.match(line.strip())), None)
    quote = f"{six_line}\n{five_line}" if five_line and len(f"{six_line}\n{five_line}") <= 400 else six_line
    return merged_title, quote


def section_candidates(title, body):
    if not title.startswith("[活动预告]") or "SideStory" not in title or CANCEL.search(body):
        return []
    lines = body.splitlines()
    reference = published_date(lines)
    if reference is None:
        return []
    candidates = []
    for index, heading in enumerate(lines):
        name = SECTION.sub("", heading)
        if name != heading and any(term in name for term in ("限时寻访", "限时上架", "限时获取")):
            end = next((i for i in range(index + 1, len(lines)) if SECTION.match(lines[i])), len(lines))
            section_lines = lines[index + 1:end]
            times = [match[1] for line in section_lines if (match := SECTION_TIME.fullmatch(line))]
        elif re.fullmatch(r"【[^】]*(?:集市|夜市|商店)[^】]*】", name) and index + 1 < len(lines):
            section_lines = [lines[index + 1]]
            match = SECTION_TIME.fullmatch(lines[index + 1])
            times = [match[1]] if match else []
        else:
            continue
        if len(times) != 1 or (match := WINDOW.fullmatch(times[0])) is None or match[7] is None:
            continue
        try:
            start = point(*match.groups()[:5], times[0], reference)
            end = point(*match.groups()[5:], times[0], reference)
            if end["day"] - start["day"] > timedelta(days=90):
                continue
            item_title, title_quote = _arknights_banner_details(name, heading, section_lines)
            data = {"title": item_title, "title_quote": title_quote, "kind": "activity", "start": start, "end": end}
            candidates.extend(ground_proposals(Proposals.model_validate({"events": [data]}), body, title))
        except ValueError:
            continue
    counts = Counter(item["title"] for item in candidates)
    return [item for item in candidates if counts[item["title"]] == 1]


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
            existing_status = existing.status if existing and existing.status != WITHHELD else None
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
                    ), automatic=True, expected=fingerprint(primary))
                    result["duplicates_closed"] += 1
                    result["duplicates_closed"] += close_duplicate_candidates(engine, revision.id, primary)
                    continue
                review_candidate(engine, batch_id, 1, ReviewRequest(
                    status="approved", reviewer=OPERATOR, event_id=prior, reason="已核对官网主日程及起止证据",
                ), automatic=True, expected=fingerprint(primary))
            except ValueError:
                result["needs_review"] += 1
            else:
                result["published"] += 1
                result["duplicates_closed"] += close_duplicate_candidates(engine, revision.id, candidates[0])
    for revision in revisions:
        for candidate in section_candidates(revision.title, revision.body):
            process_section(engine, insert, revision, candidate, result)
    for revision in revisions:
        result["duplicates_closed"] += close_references(engine, revision)
    return result


def process_section(engine, insert, revision, candidate, result):
    model = "section-" + sha256(candidate["title"].encode()).hexdigest()[:20]
    keys = {"announcement_revision_id": revision.id, "extractor": SECTION_POLICY, "model": model}
    with Session(engine) as db, db.begin():
        db.execute(insert(EventProposalBatch).values(
            **keys, candidates=[candidate], created_at=datetime.now(timezone.utc).isoformat(timespec="microseconds"),
        ).on_conflict_do_nothing(index_elements=list(keys)))
        batch_id = db.scalar(select(EventProposalBatch.id).filter_by(**keys))
        status = db.scalar(select(EventProposalReview.status).filter_by(batch_id=batch_id, candidate_index=1))
        prior = db.scalar(select(EventProposalReview.event_id).join(EventProposalBatch).join(
            AnnouncementRevision, EventProposalBatch.announcement_revision_id == AnnouncementRevision.id,
        ).where(
            AnnouncementRevision.announcement_id == revision.announcement_id,
            EventProposalBatch.extractor == SECTION_POLICY, EventProposalBatch.model == model,
            EventProposalReview.status == "approved",
            EventProposalReview.linked_event_revision_id.is_(None),
        ).order_by(EventProposalReview.id.desc()).limit(1))
        # A same-name event supported by another notice should be reconciled, not emitted again.
        conflict = db.scalar(select(Event.id).join(Announcement).where(
            Announcement.source_key == "arknights-cn", Event.title == candidate["title"], Event.active.is_(True),
            Event.announcement_id != revision.announcement_id,
            Event.starts_on == date.fromisoformat(candidate["start"]["day"]),
        ).limit(1))
    if not status or status == WITHHELD:
        if conflict:
            result["needs_review"] += 1
            return
        try:
            if already_published(engine, revision.id, candidate):
                close_candidate(engine, batch_id, 1, "同一公告的此节日程已发布", candidate)
                result["duplicates_closed"] += 1
            else:
                # The exact heading and its own time window distinguish simultaneous official sections.
                review_candidate(engine, batch_id, 1, ReviewRequest(
                    status="approved", reviewer=OPERATOR, event_id=prior, distinct=not bool(prior),
                    reason="已核对官网独立章节及其专属起止时间",
                ), automatic=True, expected=fingerprint(candidate))
                result["published"] += 1
        except ValueError:
            result["needs_review"] += 1
            return
    elif status != "approved" and not already_published(engine, revision.id, candidate):
        return
    result["duplicates_closed"] += close_historical(engine, revision.id, lambda item: (
        item.get("title_quote") == candidate["title_quote"] and item.get("title") == candidate["title_quote"]
    ), "已按该章节的官网证据核实并发布")


def close_candidate(engine, batch_id, number, reason, candidate):
    review_candidate(engine, batch_id, number, ReviewRequest(status="rejected", reviewer=OPERATOR, reason=reason),
                     automatic=True, expected=fingerprint(candidate))


def close_historical(engine, revision_id, matches, reason):
    with Session(engine) as db:
        batches = db.scalars(select(EventProposalBatch).where(
            EventProposalBatch.announcement_revision_id == revision_id,
            EventProposalBatch.extractor.not_in((POLICY, SECTION_POLICY)),
        )).all()
        completed = {(row.batch_id, row.candidate_index) for row in db.scalars(
            select(EventProposalReview).where(
                EventProposalReview.announcement_revision_id == revision_id, EventProposalReview.status != WITHHELD,
            )
        )}
    closed = 0
    for batch in batches:
        for number, item in enumerate(batch.candidates, 1):
            if (batch.id, number) in completed or not matches(item):
                continue
            try:
                close_candidate(engine, batch.id, number, reason, item)
            except ValueError:
                continue
            closed += 1
    return closed


def close_references(engine, revision):
    lines = revision.body.splitlines()
    if revision.title.startswith("[活动预告]") and "SideStory" in revision.title:
        included = {line for line, next_line in zip(lines, lines[1:]) if
                    SECTION.match(line) and "采购中心" in line and "可兑换内容追加" in line
                    and next_line.startswith("更新时间：") and WINDOW.fullmatch(next_line.removeprefix("更新时间：")) is None}
        return close_historical(engine, revision.id, lambda item: (
            item.get("title_quote") in included and item["title"] == item["title_quote"] and
            item.get("start") and item.get("end") and item["start"]["day"] == item["end"]["day"]
            and item["start"].get("clock") == item["end"].get("clock")
        ), "采购中心内容随版本更新，官网未列独立限时区间")
    if "维护公告" not in revision.title:
        return 0
    with Session(engine) as db:
        live = list(db.scalars(select(Event.title).join(Announcement).where(
            Announcement.source_key == "arknights-cn", Event.kind == "activity", Event.active.is_(True),
            Event.announcement_id != revision.announcement_id,
        )))
    references = [line for line in lines if "详情请参照官方相关公告" in line
                  and (name := re.search(r"SideStory(「[^」]+」)", line))
                  and any(name[1] in title for title in live)]
    return close_historical(engine, revision.id, lambda item: (
        item["kind"] == "activity" and item["start"] is None and bool(item.get("title_quote"))
        and any(item["title_quote"] in line for line in references)
    ), "维护公告引用的活动已有独立官网日程")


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
            select(EventProposalReview).where(
                EventProposalReview.announcement_revision_id == revision_id, EventProposalReview.status != WITHHELD,
            )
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
                ), automatic=True, expected=fingerprint(item))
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
