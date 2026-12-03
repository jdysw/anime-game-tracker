from collections import defaultdict
from datetime import date
from typing import Literal

from fastapi import FastAPI, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from apps.api.admin import review_router
from apps.api.db import make_engine
from apps.api.models import Announcement, AnnouncementRevision, Event, EventProposalReview, EventRevision, Source

app = FastAPI(title="国服二游资讯聚合")
engine = make_engine()
app.include_router(review_router(lambda: engine))


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/ready")
def ready():
    try:
        with Session(engine) as db:
            db.execute(select(AnnouncementRevision.archive_key).limit(0))
            db.execute(select(Announcement.official_url).limit(0))
    except SQLAlchemyError:
        raise HTTPException(503, "数据库尚未就绪") from None
    return {"status": "ready"}


def evidence(revision, event_key, excerpt, announcement):
    return {
        "id": revision.id, "title": revision.title, "url": announcement.public_url(revision.url),
        "observed_at": revision.observed_at,
        "excerpt": excerpt or next(
            (line.strip() for line in revision.body.splitlines()
             if line.strip().startswith(event_key + "|")),
            None,
        ),
    }


def event_fields(item):
    return {
        "title": item.title, "kind": item.kind, "starts_on": item.starts_on,
        "ends_on": item.ends_on, "active": item.active,
        "starts_at": item.starts_at, "ends_at": item.ends_at,
    }


@app.get("/events")
def events(start: date, end: date, kind: Literal["launch", "version", "activity"] | None = None):
    if start >= end or (end - start).days > 100:
        raise HTTPException(422, "日期范围必须在 1 至 100 天之间")
    query = select(Event, Source, AnnouncementRevision, Announcement).join(
        Announcement, Event.announcement_id == Announcement.id,
    ).join(Source, Announcement.source_key == Source.key).join(
        AnnouncementRevision, Event.evidence_id == AnnouncementRevision.id,
    ).where(
        Event.active.is_(True), Source.region == "CN", Event.starts_on < end,
        func.coalesce(Event.ends_on, Event.starts_on) >= start,
    )
    if kind:
        query = query.where(Event.kind == kind)
    with Session(engine) as db:
        return [
            {"id": event.id, "game": source.game, "source": source.name,
             "evidence": evidence(revision, event.event_key, event.evidence_excerpt, announcement), **event_fields(event)}
            for event, source, revision, announcement in db.execute(query.order_by(Event.starts_on, Event.id))
        ]


@app.get("/games")
def games() -> list[str]:
    with Session(engine) as db:
        return list(db.scalars(
            select(Source.game).where(Source.region == "CN").distinct().order_by(Source.game),
        ))


@app.get("/events/{event_id}/history")
def history(event_id: int):
    with Session(engine) as db:
        event = db.get(Event, event_id)
        if event is None:
            raise HTTPException(404, "事件不存在")
        announcement = db.get(Announcement, event.announcement_id)
        query = select(EventRevision, AnnouncementRevision).join(
            AnnouncementRevision, EventRevision.evidence_id == AnnouncementRevision.id,
        ).where(EventRevision.event_id == event_id).order_by(EventRevision.id.desc())
        related = defaultdict(dict)
        sources = select(EventProposalReview, AnnouncementRevision, Source, Announcement).join(
            AnnouncementRevision, EventProposalReview.announcement_revision_id == AnnouncementRevision.id,
        ).join(Announcement).join(Source).where(
            EventProposalReview.event_id == event_id,
            EventProposalReview.linked_event_revision_id.is_not(None),
        ).order_by(EventProposalReview.id.desc())
        for review, revision, source, linked in db.execute(sources):
            related[review.linked_event_revision_id].setdefault(
                revision.announcement_id,
                {"source": source.name, **evidence(revision, event.event_key, review.linked_evidence_excerpt, linked)},
            )
        return [
            {"id": change.id, "evidence": evidence(revision, event.event_key, change.evidence_excerpt, announcement),
             "related_sources": list(related[change.id].values()),
             **event_fields(change)}
            for change, revision in db.execute(query)
        ]
