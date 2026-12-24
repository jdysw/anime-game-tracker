import inspect
import logging
import re
from collections import Counter
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import delete, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from apps.api.banner_previews import GENERIC_BANNER_ALIAS, MIXED_TITLE
from apps.api.calendar_visibility import activity_type
from apps.api.game_identity import actual_game_name
from apps.api.game_registry import infer_pool_type
from apps.api.models import (
    Announcement,
    AnnouncementRevision,
    Event,
    EventProposalBatch,
    EventProposalReview,
    Source,
)
from apps.api.title_normalization import normalize_event_title
from workers.ocr import is_allowed_media_url
from workers.processors.proposals import announcement_reference_day
from workers.publishers.candidate_policy import (
    fingerprint,
    manual_decisions,
    rejected_subject,
    subject,
    timing,
)
from workers.publishers.event_matching import (
    R1999_SOURCES,
    bracketed_lead_name,
    game_event_rows,
)
from workers.publishers.review import WITHHELD, ReviewRequest, review_candidate
from workers.publishers.review_view import current_revisions
from workers.version_evidence import version_number, version_phase

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


def shanghai_observed_day(raw: str | date | datetime | None) -> date | None:
    if not raw:
        return None
    if isinstance(raw, datetime):
        dt = raw if raw.tzinfo is not None else raw.replace(tzinfo=timezone.utc)
        return dt.astimezone(SHANGHAI_TZ).date()
    if isinstance(raw, date):
        return raw
    text = str(raw).strip()
    if not text:
        return None
    if len(text) == 10 and text[4] == "-" and text[7] == "-":
        try:
            return date.fromisoformat(text)
        except ValueError:
            return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(SHANGHAI_TZ).date()


def _parse_observed_day(raw: str | None) -> date | None:
    return shanghai_observed_day(raw)


def _candidate_identity(candidate):
    def endpoint(point):
        if not point:
            return None
        return tuple(point.get(key) for key in ("day", "clock", "quote", "anchored_event_id"))
    return (candidate["kind"], candidate["title"], candidate.get("title_quote"),
            endpoint(candidate.get("start")), endpoint(candidate.get("end")))


def _candidate_evidence(revision, *, use_ocr, ignore_media):
    body = tuple(line.strip() for line in revision.body.splitlines() if line.strip()
                 and not (ignore_media and is_allowed_media_url(line.strip())))
    return revision.title, body, revision.ocr_text if use_ocr else None


def _without_settled_candidates(db, revision, extractor, candidates, *, use_ocr, ignore_media, decisions, outcomes, trace=False):
    current = _candidate_evidence(revision, use_ocr=use_ocr, ignore_media=ignore_media)
    equivalent_revisions = []
    for prior in db.scalars(select(AnnouncementRevision).where(
        AnnouncementRevision.announcement_id == revision.announcement_id, AnnouncementRevision.id < revision.id,
    ).order_by(AnnouncementRevision.id.desc())):
        if _candidate_evidence(prior, use_ocr=use_ocr, ignore_media=ignore_media) != current:
            break
        equivalent_revisions.append(prior.id)
    rows = db.execute(select(EventProposalReview, EventProposalBatch)
        .join(EventProposalBatch, EventProposalReview.batch_id == EventProposalBatch.id)
        .outerjoin(Event, EventProposalReview.event_id == Event.id)
        .where(EventProposalBatch.announcement_revision_id.in_(equivalent_revisions),
               EventProposalBatch.extractor == extractor,
               or_(EventProposalReview.status == "rejected",
                   (EventProposalReview.status == "approved") & Event.active.is_(True)))
        .order_by(EventProposalReview.id)) if equivalent_revisions else ()
    settled = {
        _candidate_identity(batch.candidates[review.candidate_index - 1]): (review, batch)
        for review, batch in rows
        if 0 < review.candidate_index <= len(batch.candidates)
    }
    for candidate in candidates:
        decision = decisions.get((subject(candidate), timing(candidate)))
        if decision:
            review, batch = decision
            if (batch.announcement_revision_id, batch.extractor, batch.model) != (revision.id, extractor, "official-structure"):
                settled[_candidate_identity(candidate)] = decision
    reused = [candidate for candidate in candidates if _candidate_identity(candidate) in settled]
    if trace and reused:
        insert = sqlite_insert if db.bind.dialect.name == "sqlite" else pg_insert
        keys = dict(announcement_revision_id=revision.id, extractor=extractor, model="settled-trace-v1")
        observed = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        batch_id = db.scalar(insert(EventProposalBatch).values(
            **keys, candidates=reused, created_at=observed,
        ).on_conflict_do_nothing(index_elements=list(keys)).returning(EventProposalBatch.id))
        if not batch_id:
            outcomes["unchanged"] += len(reused)
        if batch_id:
            outcomes["inherited"] += len(reused)
            for index, candidate in enumerate(reused, 1):
                review, original = settled[_candidate_identity(candidate)]
                db.add(EventProposalReview(
                    batch_id=batch_id, candidate_index=index, announcement_revision_id=revision.id,
                    status="carried", reviewer=review.reviewer, reviewed_at=observed,
                    request={"reason": review.request.get("reason", ""), "original_batch_id": original.id,
                             "original_number": review.candidate_index, "original_status": review.status,
                             "original_event_id": review.event_id},
                ))
    return [candidate for candidate in candidates if _candidate_identity(candidate) not in settled]


def _call_extract(extract, title, body, versions, *, observed_day: date | None = None):
    params = inspect.signature(extract).parameters
    kwargs = {"observed_day": observed_day} if "observed_day" in params else {}
    positional = [
        p for p in params.values()
        if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]
    if len(positional) >= 3:
        return extract(title, body, versions, **kwargs)
    return extract(title, body, **kwargs)


def _same_candidate_schedule(event, candidate):
    start = candidate["start"]
    if event.starts_on != date.fromisoformat(start["day"]):
        return False
    end = candidate.get("end")
    fields = [(event.starts_at, start.get("clock"))]
    if end:
        fields.extend([(event.ends_on, date.fromisoformat(end["day"])), (event.ends_at, end.get("clock"))])
    return all(before is None or after is None or before == after for before, after in fields)


def _same_banner_pool(game, left, right):
    if MIXED_TITLE.search(left) or MIXED_TITLE.search(right):
        return bool(MIXED_TITLE.search(left) and MIXED_TITLE.search(right))
    return infer_pool_type(game, left) == infer_pool_type(game, right)


def _named_banner(title):
    clean = re.sub(r"(?:即将开启|现已开启|预告|公告|说明)$", "", title).strip()
    return bool(clean and not GENERIC_BANNER_ALIAS.fullmatch(clean))


NON_SCHEDULE_OCR_TITLE_RE = re.compile(
    r"互动抽奖|转发抽奖|四格漫画|倒计时|预约人数|角色扉页|同谋情报|EP丨|壁纸|表情包|答谢"
    r"|音乐专辑|上架音乐平台|盲盒|交通卡|创作激励|角色档案|学员档案|奇波图鉴|角色前瞻|角色PV"
    r"|幕后创作|活动奖励家具|新增服饰|赠送头像|定制头像|延迟开服|动画区特别活动|百屏共贺|箱外回音"
)


def review_official_source(engine, source_key, extractor, reviewer, extract, *, match_version_number=False,
                           guard_update=None, revision_id=None, include_unrecognized_media=False, use_ocr=False,
                           skip_confirmed=False, ocr_fallback=True, stats=None):
    with Session(engine) as db:
        source = db.get(Source, source_key)
        query = current_revisions(include_unrecognized_media=include_unrecognized_media).join(Announcement).where(
            Announcement.source_key == source_key,
        )
        if use_ocr:
            query = query.where(AnnouncementRevision.ocr_status.in_(("done", "partial")))
        if revision_id is not None:
            query = query.where(AnnouncementRevision.id == revision_id)
        revisions = db.scalars(query.order_by(AnnouncementRevision.id)).all()
        versions = list(db.scalars(select(Event).join(Announcement).where(
            Announcement.source_key == source_key,
            Event.kind == "version",
            Event.active.is_(True),
        ).order_by(Event.starts_on.desc(), Event.id.desc())))
    result = {"published": 0, "needs_review": 0}
    outcomes = Counter(dict.fromkeys(("created", "updated", "linked", "unchanged", "inherited", "failed"), 0))
    reasons = Counter()
    insert = sqlite_insert if engine.dialect.name == "sqlite" else pg_insert
    for revision in revisions:
        keys = {"announcement_revision_id": revision.id, "extractor": extractor, "model": "official-structure"}
        candidates = []
        texts = ([text for url, text in (revision.ocr_images or {}).items()
                  if url.startswith("https://") and isinstance(text, str) and text]
                 or [revision.ocr_text]) if use_ocr else [revision.body]
        observed_day = (
            announcement_reference_day(revision.body, revision.observed_at)
            if use_ocr
            else _parse_observed_day(revision.observed_at)
        )
        for body in texts:
            if not body:
                continue
            for candidate in _call_extract(extract, revision.title, body, versions, observed_day=observed_day):
                if use_ocr and candidate.get("start") and candidate["kind"] == "activity" and not candidate.get("end"):
                    candidate = {**candidate, "start": None,
                                 "automation_note": "图片只识别出单侧活动时间，需核对完整时段。"}
                if candidate not in candidates:
                    candidates.append(candidate)
        if use_ocr and ocr_fallback and not candidates and revision.ocr_text and not NON_SCHEDULE_OCR_TITLE_RE.search(revision.title):
            candidates = [{
                "kind": "activity", "title": revision.title, "title_quote": revision.title,
                "start": None, "end": None,
                "automation_note": "图片已识别，但未提取出可自动核验的日程，需查看原图。",
            }]
        if candidates:
            with Session(engine, expire_on_commit=False) as db, db.begin():
                decisions = manual_decisions(db, revision.announcement_id)
                candidates = _without_settled_candidates(
                    db, revision, extractor, candidates, use_ocr=use_ocr, decisions=decisions, outcomes=outcomes,
                    ignore_media=not use_ocr and source_key.endswith("-cn-bili"), trace=True,
                )
        if (use_ocr or skip_confirmed) and source is not None and candidates:
            game = actual_game_name(source, revision) or source.game
            with Session(engine) as db:
                confirmed = {
                    (event.kind, normalize_event_title(game, event.kind, event.title, excerpt=event.evidence_excerpt or ""),
                     event.starts_on.isoformat(), event.starts_at, event.ends_on.isoformat() if event.ends_on else None,
                     event.ends_at)
                    for event in db.scalars(select(Event).where(
                        Event.announcement_id == revision.announcement_id, Event.active.is_(True),
                    ))
                }
            relevant = []
            for candidate in candidates:
                start, end = candidate.get("start") or {}, candidate.get("end") or {}
                identity = (
                    candidate["kind"], normalize_event_title(game, candidate["kind"], candidate["title"],
                                                            excerpt=candidate.get("title_quote") or ""),
                    start.get("day"), start.get("clock"), end.get("day"), end.get("clock"),
                )
                if identity not in confirmed:
                    relevant.append(candidate)
            outcomes["unchanged"] += len(candidates) - len(relevant)
            candidates = relevant
        if not candidates:
            continue
        with Session(engine, expire_on_commit=False) as db, db.begin():
            db.execute(insert(EventProposalBatch).values(
                **keys, candidates=candidates, created_at=datetime.now(timezone.utc).isoformat(timespec="microseconds"),
            ).on_conflict_do_nothing(index_elements=list(keys)))
            batch = db.scalar(select(EventProposalBatch).filter_by(**keys).with_for_update())
            batch_id = batch.id
            reviewed_indices = set(db.scalars(
                select(EventProposalReview.candidate_index).filter_by(batch_id=batch_id)
                .where(EventProposalReview.status != WITHHELD),
            ))
            if not reviewed_indices and batch.candidates != candidates:
                # A parse revision can add or reorder candidates. Rebuild only provisional decisions.
                db.execute(delete(EventProposalReview).filter_by(batch_id=batch_id, status=WITHHELD))
                batch.candidates = candidates
            elif reviewed_indices:
                previous = batch.candidates
                identity_fields = ("kind", "title", "title_quote")
                same_order = len(previous) == len(candidates) and all(
                    all(old.get(key) == new.get(key) for key in identity_fields)
                    for old, new in zip(previous, candidates)
                )
                if same_order:
                    candidates = [
                        old if index in reviewed_indices else new
                        for index, (old, new) in enumerate(zip(previous, candidates), 1)
                    ]
                    changed = [index for index, (old, new) in enumerate(zip(previous, candidates), 1) if old != new]
                    if changed:
                        db.execute(delete(EventProposalReview).filter_by(batch_id=batch_id, status=WITHHELD)
                                   .where(EventProposalReview.candidate_index.in_(changed)))
                        batch.candidates = candidates
                else:
                    candidates = previous
            extractors = [extractor]
            if source_key == "re1999-cn-weibo":
                extractors.append("manual-official-weibo")
            prior_events = db.scalars(select(Event).select_from(EventProposalReview).join(EventProposalBatch).join(
                AnnouncementRevision, EventProposalBatch.announcement_revision_id == AnnouncementRevision.id,
            ).join(Event, EventProposalReview.event_id == Event.id).where(
                EventProposalBatch.extractor.in_(extractors), Event.announcement_id == revision.announcement_id,
                AnnouncementRevision.announcement_id == revision.announcement_id,
                EventProposalReview.status == "approved",
                EventProposalReview.linked_event_revision_id.is_(None),
                Event.active.is_(True),
            )).unique().all()
        for index, candidate in enumerate(candidates, 1):
            if index in reviewed_indices:
                outcomes["unchanged"] += 1
                continue

            def defer(code, message, batch_id=batch_id, index=index, candidate=candidate):
                reasons[code] += 1
                result["needs_review"] += 1
                try:
                    review_candidate(engine, batch_id, index, ReviewRequest(
                        status=WITHHELD, reviewer=reviewer, reason=message,
                    ), expected=fingerprint(candidate), reason_code=code, automatic=True)
                except ValueError:
                    # A concurrent decision or replacement wins.
                    outcomes["failed"] += 1

            if rejected_subject(decisions, candidate):
                defer("previous_rejection", "该日程曾被驳回，时间或证据发生变化，请人工复核")
                continue
            if not candidate.get("start"):
                defer("missing_start", "缺少可核验的开始时间")
                continue
            request_kwargs = {"status": "approved", "reviewer": reviewer, "reason": "已核对官方公告的北京时间"}
            if use_ocr and source is not None:
                game = actual_game_name(source, revision) or source.game
                candidate_title = normalize_event_title(game, candidate["kind"], candidate["title"],
                                                        excerpt=candidate.get("title_quote") or "")
                with Session(engine) as db:
                    same_announcement = db.scalars(select(Event).where(
                        Event.announcement_id == revision.announcement_id,
                        Event.kind == candidate["kind"], Event.active.is_(True),
                    )).all()
                if any(event.title == candidate["title"] or normalize_event_title(
                    game, event.kind, event.title, excerpt=event.evidence_excerpt or "",
                ) == candidate_title for event in same_announcement):
                    defer("ocr_conflict", "图片与同公告已发布日程重叠")
                    continue
                request_kwargs["reason"] = "已核对官方动态图片的日期引文"
            match_r1999 = (source_key in R1999_SOURCES and candidate["kind"] == "activity"
                          and actual_game_name(source, revision) == "重返未来：1999")
            if match_r1999:
                request_kwargs["reason"] = "已核对活动名称、时间和官方来源"
            elif prior_events and not use_ocr:
                game = actual_game_name(source, revision) or source.game
                normalized = normalize_event_title(game, candidate["kind"], candidate["title"],
                                                   excerpt=candidate.get("title_quote") or "")
                matches = [event for event in prior_events if event.kind == candidate["kind"]
                           and event.title in (candidate["title"], normalized)]
                if len(matches) > 1:
                    matches = [event for event in matches if _same_candidate_schedule(event, candidate)]
                    if len(matches) != 1:
                        defer("ambiguous_update", "同一公告下存在多个同名日程，请核对更新对象")
                        continue
                if not matches and len(candidates) == 1:
                    if len(prior_events) == 1 and guard_update and guard_update(prior_events[0], candidate):
                        matches = prior_events
                    else:
                        defer("ambiguous_update", "公告修订后无法唯一确认原日程，请人工核对")
                        continue
                if matches:
                    target = matches[0]
                    if guard_update and not guard_update(target, candidate):
                        defer("update_conflict", "修订内容未通过来源更新规则")
                        continue
                    request_kwargs["event_id"] = target.id
            if not match_r1999 and not request_kwargs.get("event_id") and source is not None:
                start = candidate["start"]
                version = (
                    version_number(candidate["title"])
                    if match_version_number and candidate["kind"] == "version" else None
                )
                with Session(engine) as db:
                    dup_criteria = [Event.kind == candidate["kind"], Event.starts_on == date.fromisoformat(start["day"])]
                    if start.get("clock"):
                        dup_criteria.append(or_(Event.starts_at.is_(None), Event.starts_at == start["clock"]))
                    match_rows = game_event_rows(db, source, revision, *dup_criteria)[:10]
                    same_version = [
                        event for event, _, _ in game_event_rows(db, source, revision, Event.kind == "version")
                        if event.announcement_id != revision.announcement_id
                        and version_number(event.title) == version
                        and version_phase(event.title) == version_phase(candidate["title"])
                    ] if version else []
                if same_version:
                    schedules = {(event.starts_on, event.starts_at, event.ends_on, event.ends_at) for event in same_version}
                    canonical = min(same_version, key=lambda event: event.id)
                    if len(schedules) != 1 or not _same_candidate_schedule(canonical, candidate):
                        defer("version_conflict", "版本号相同但日程不一致")
                        continue
                    request_kwargs["link_event_id"] = canonical.id
                    request_kwargs["reason"] = "已核对版本号和日期，关联同一版本的官方公告"
                elif match_rows:
                    game_name = actual_game_name(source, revision) or source.game
                    cand_norm_title = normalize_event_title(
                        game_name, candidate["kind"], candidate["title"], excerpt=candidate.get("title_quote") or "",
                    )
                    cand_act_type = (
                        activity_type(game_name, cand_norm_title, candidate.get("title_quote") or "")
                        if candidate["kind"] == "activity" else None
                    )
                    same_title = next((
                        item for item, _, _ in match_rows
                        if item.announcement_id != revision.announcement_id
                        and (
                            item.title == candidate["title"]
                            or normalize_event_title(game_name, item.kind, item.title, excerpt=item.evidence_excerpt or "") == cand_norm_title
                        )
                        and _same_candidate_schedule(item, candidate)
                        and (cand_act_type != "banner" or (
                            _named_banner(cand_norm_title) and _same_banner_pool(game_name, item.title, candidate["title"])
                        ))
                    ), None)
                    cross_same_schedule = [
                        (item, existing_source)
                        for item, existing_source, _ in match_rows
                        if item.announcement_id != revision.announcement_id
                        and existing_source.key != source_key
                        and _same_candidate_schedule(item, candidate)
                        and (
                            candidate["kind"] != "activity"
                            or activity_type(game_name, item.title, item.evidence_excerpt or "") == cand_act_type
                        )
                    ]
                    cand_lead = bracketed_lead_name(cand_norm_title) or bracketed_lead_name(candidate["title"])
                    lead_matches = [
                        item for item, _ in cross_same_schedule
                        if cand_lead and (cand_act_type != "banner" or (
                            _named_banner(cand_lead) and _same_banner_pool(game_name, item.title, candidate["title"])
                        )) and (
                            bracketed_lead_name(item.title) == cand_lead
                            or bracketed_lead_name(
                                normalize_event_title(game_name, item.kind, item.title, excerpt=item.evidence_excerpt or "")
                            ) == cand_lead
                        )
                    ]
                    if same_title is not None:
                        request_kwargs["link_event_id"] = same_title.id
                        request_kwargs["reason"] = "已核对官网北京时间证据，关联已有日程"
                    elif len(lead_matches) == 1:
                        request_kwargs["link_event_id"] = lead_matches[0].id
                        request_kwargs["reason"] = "已核对跨来源同名活动与北京时间，关联已有日程"
                    elif source_key.endswith("-cn-bili") and cross_same_schedule:
                        defer("source_conflict", "不同来源的同时间日程无法确认归属")
                        continue
                    elif all(
                        item.title != candidate["title"]
                        and normalize_event_title(game_name, item.kind, item.title, excerpt=item.evidence_excerpt or "") != cand_norm_title
                        for item, _, _ in match_rows
                    ):
                        request_kwargs["distinct"] = True
                        request_kwargs["reason"] = "已核对官网北京时间证据，为独立活动"
            try:
                before = outcomes["replayed"]
                review_candidate(engine, batch_id, index, ReviewRequest(**request_kwargs), match_r1999=match_r1999,
                                 expected=fingerprint(candidate), automatic=True, outcomes=outcomes)
            except ValueError as exc:
                message = str(exc)
                code = ("title" if "标题" in message else "duplicate" if "重复" in message else "schedule_conflict" if "冲突" in message
                        else "stale" if "已修订" in message or "已变化" in message else "validation")
                defer(code, "自动校验未通过，请核对证据和日程归属")
            else:
                result["published"] += int(before == outcomes["replayed"])
                if candidate["kind"] == "version":
                    with Session(engine) as db:
                        versions = list(db.scalars(select(Event).join(Announcement).where(
                            Announcement.source_key == source_key,
                            Event.kind == "version",
                            Event.active.is_(True),
                        ).order_by(Event.starts_on.desc(), Event.id.desc())))
    report = {**outcomes, "needs_review": result["needs_review"], "reasons": dict(reasons)}
    if stats is not None:
        stats.update(report)
    logging.getLogger(__name__).info("official_review %s %s %s", source_key, extractor, report)
    return result
