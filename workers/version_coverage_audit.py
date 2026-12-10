import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from apps.api.game_identity import actual_game_name
from apps.api.game_registry import GAME_REGISTRY
from apps.api.models import Announcement, AnnouncementRevision, Event, EventProposalBatch, EventProposalReview, Source
from apps.api.title_normalization import normalize_event_title
from workers.endfield_review import version_activity_candidates
from workers.ocr_recap_extract import nte_recap_weapon_candidates, nte_recap_weapon_cards
from workers.processors.proposals import announcement_reference_day
from workers.version_evidence import version_number

AUDIT_GAMES = ("明日方舟：终末地", "原神", "异环")
VERSION_NOTICE = re.compile(r"版本.{0,12}(?:说明|汇总|回顾|公告)|前瞻.{0,12}(?:回顾|长图)|全新版本活动")
CONFIRMED_VERSION_DAY = re.compile(r"(?:将于|定于)\s*(?:(20\d{2})年)?(\d{1,2})月(\d{1,2})日(?:版本更新后开启|上线|开启)")


def version_audit(db, previews=(), *, now=None):
    now = now or datetime.now(timezone.utc)
    latest = select(func.max(AnnouncementRevision.id)).group_by(AnnouncementRevision.announcement_id)
    sources = {key for game in AUDIT_GAMES for key in GAME_REGISTRY[game].official_sources}
    archive = db.execute(select(AnnouncementRevision, Announcement, Source).select_from(AnnouncementRevision)
        .join(Announcement).join(Source)
        .where(Source.key.in_(sources), AnnouncementRevision.id.in_(latest),
               AnnouncementRevision.observed_at >= (now - timedelta(days=45)).date().isoformat())
        .order_by(AnnouncementRevision.id.desc()))
    notices = [(r, a, source) for r, a, source in archive if VERSION_NOTICE.search(r.title)]
    if not notices:
        return []
    revision_ids = [r.id for r, _, _ in notices]
    batches = defaultdict(list)
    for batch in db.scalars(select(EventProposalBatch).where(EventProposalBatch.announcement_revision_id.in_(revision_ids))):
        batches[batch.announcement_revision_id].append(batch)
    batch_ids = [batch.id for group in batches.values() for batch in group]
    reviews = {(r.batch_id, r.candidate_index): r for r in db.scalars(
        select(EventProposalReview).where(EventProposalReview.batch_id.in_(batch_ids)),
    )}
    active = {}
    versions = []
    for event, evidence, source in db.execute(select(Event, AnnouncementRevision, Source).select_from(Event)
        .join(AnnouncementRevision, Event.evidence_id == AnnouncementRevision.id)
        .join(Announcement, AnnouncementRevision.announcement_id == Announcement.id)
        .join(Source).where(Event.active.is_(True), Source.region == "CN")):
        game = actual_game_name(source, evidence)
        if game in AUDIT_GAMES:
            active[event.id] = (game, event)
            if game == AUDIT_GAMES[0] and event.kind == "version":
                versions.append(event)

    def key(game, candidate):
        start, end = candidate.get("start") or {}, candidate.get("end") or {}
        return (normalize_event_title(game, candidate["kind"], candidate["title"]),
                start.get("day"), start.get("clock"), end.get("day"), end.get("clock"))

    result = []
    preview_versions = {(item["game"], item["version"], item["announced_on"]) for item in previews
                        if item["kind"] == "version" and item["status"] == "official_preview"}
    for revision, announcement, source in notices:
        game = source.game
        if game not in AUDIT_GAMES:
            continue
        reference = announcement_reference_day(revision.body, revision.observed_at)
        expected = {}
        if game == AUDIT_GAMES[0]:
            expected.update({key(game, c): c for c in version_activity_candidates(revision.title, revision.body, versions)})
        if game == "异环":
            texts = [t for url, t in (revision.ocr_images or {}).items() if url.startswith("https://") and isinstance(t, str)]
            for body in texts or [revision.ocr_text or ""]:
                for c in nte_recap_weapon_candidates(revision.title, body, observed_day=reference):
                    expected[key(game, c)] = c
                valid_names = {c["title"].split("」", 1)[0].lstrip("「") for c in expected.values()}
                for name, _, _ in nte_recap_weapon_cards(revision.title, body):
                    if name not in valid_names:
                        c = {"kind": "activity", "title": f"「{name}」弧盘研募", "start": None}
                        expected[key(game, c)] = c
        version = version_number(revision.title)
        if reference and version and "前瞻" in revision.title and (day := CONFIRMED_VERSION_DAY.search(revision.body)):
            try:
                date = reference.replace(year=int(day[1] or reference.year), month=int(day[2]), day=int(day[3]))
            except ValueError:
                pass
            else:
                c = {"kind": "version", "title": f"{version}版本更新",
                     "start": {"day": date.isoformat()}}
                expected[key(game, c)] = c

        extracted = defaultdict(list)
        for batch in batches[revision.id]:
            for number, candidate in enumerate(batch.candidates, 1):
                identity = key(game, candidate)
                expected.setdefault(identity, candidate)
                extracted[identity].append((batch, reviews.get((batch.id, number))))
        for identity, candidate in expected.items():
            title, day, clock, end_day, end_clock = identity
            history = extracted[identity]
            event = next((active[event_id][1] for _, review in history if review
                          if (event_id := review.event_id or review.request.get("original_event_id")) in active), None)
            if not event and day:
                for (event_game, item) in active.values():
                    if event_game != game or item.kind != candidate["kind"] or item.starts_on.isoformat() != day:
                        continue
                    if ((clock and item.starts_at != clock)
                            or (end_day and (not item.ends_on or item.ends_on.isoformat() != end_day))
                            or (end_clock and item.ends_at != end_clock)):
                        continue
                    if (normalize_event_title(game, item.kind, item.title) == title
                            or item.kind == "version" and version_number(item.title) == version_number(candidate["title"])):
                        event = item
                        break
            state = ("published" if event else "review" if any(not review or review.status == "withheld" for _, review in history)
                     else "rejected" if history and all(review.status == "rejected" or review.request.get("original_status") == "rejected"
                                                        for _, review in history)
                     else "unextracted" if day else "missing_evidence")
            if not event and candidate["kind"] == "version" and (game, version, day) in preview_versions:
                state = "official_preview"
            result.append({"game": game, "version": version_number(revision.title), "title": candidate["title"],
                           "day": day, "status": state, "source_url": announcement.public_url(revision.url),
                           "source_title": revision.title, "revision_id": revision.id,
                           "batch_id": history[0][0].id if history else None, "event_id": event.id if event else None})
    return result
