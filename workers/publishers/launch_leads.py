from datetime import datetime, timezone
from hashlib import sha256
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from apps.api.models import Announcement, AnnouncementRevision, Event, EventProposalBatch, EventProposalReview, Source
from workers.collection_status import recent_launch_leads
from workers.processors.proposals import Proposals
from workers.publishers.event_matching import possible_duplicates
from workers.publishers.review import ReviewRequest, review_candidate


def publish_launch_lead(engine, game_id, game, official_url, evidence, start, operator):
    now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    title = f"{game} · 开服"
    candidate = {
        "kind": "launch", "title": title, "title_quote": title,
        "start": start.model_dump(mode="json"), "end": None,
    }
    Proposals.model_validate({"events": [candidate]}, context={
        "announcement_body": evidence, "announcement_title": title,
        "reference_day": datetime.fromisoformat(now).astimezone(ZoneInfo("Asia/Shanghai")).date(),
    })
    with Session(engine) as db, db.begin():
        if engine.dialect.name == "sqlite":
            db.execute(text("BEGIN IMMEDIATE"))
        else:
            db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended("tracker:launch-lead:" + game_id, 0))))
        if not any(item["game_id"] == game_id for item in recent_launch_leads(db)):
            raise ValueError("线索不在最近 30 天的发现记录中，请刷新后重试")
        key = "manual-launch-" + game_id
        source = db.get(Source, key)
        if source is None:
            source = Source(key=key, name="官方开服公告 · 人工核验", game=game,
                            url=official_url, region="CN")
            db.add(source)
            db.flush()
        elif source.game != game:
            raise ValueError("该线索已关联其他游戏名称")
        announcement = db.scalar(select(Announcement).filter_by(source_key=key, external_id=game_id))
        if announcement is None:
            announcement = Announcement(source_key=key, external_id=game_id, observed_at=now)
            db.add(announcement)
            db.flush()
        digest = sha256((official_url + "\n" + evidence + "\n" + start.model_dump_json()).encode()).hexdigest()
        revision = db.scalar(select(AnnouncementRevision).filter_by(announcement_id=announcement.id)
                             .order_by(AnnouncementRevision.id.desc()).limit(1))
        if revision is None or revision.digest != digest:
            revision = AnnouncementRevision(announcement_id=announcement.id, digest=digest, title=title,
                                            url=official_url, body=evidence, observed_at=now,
                                            content_kind="official_article")
            db.add(revision)
            db.flush()
            announcement.latest_revision_id = revision.id
        batch = db.scalar(select(EventProposalBatch).filter_by(
            announcement_revision_id=revision.id, extractor="manual-launch-lead", model="operator",
        ))
        if batch is None:
            batch = EventProposalBatch(announcement_revision_id=revision.id, extractor="manual-launch-lead",
                                       model="operator", created_at=now, candidates=[candidate])
            db.add(batch)
            db.flush()
        batch_id = batch.id
        decision = db.scalar(select(EventProposalReview).filter_by(batch_id=batch_id, candidate_index=1))
        if decision and decision.status == "approved" and decision.event_id:
            published = db.get(Event, decision.event_id)
            if published and published.active:
                return published.id
        event = db.scalar(select(Event).filter_by(announcement_id=announcement.id, kind="launch")
                          .order_by(Event.id).limit(1))
        if event and event.active and event.evidence_id == revision.id:
            return event.id
        event_id = event.id if event else None
        matches = [] if event else possible_duplicates(db, source, revision, "launch", start.day, start.clock)
        link_id = matches[0].id if len(matches) == 1 else None
    _, event_id = review_candidate(engine, batch_id, 1, ReviewRequest(
        reviewer=operator, status="approved", reason="核验新游开服的官方公告",
        event_id=event_id, link_event_id=link_id,
    ))
    return event_id
