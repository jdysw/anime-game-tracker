import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apps.api import main
from apps.api.db import make_engine
from apps.api.models import Announcement, AnnouncementRevision, Event, EventProposalBatch, EventProposalReview, Source
from workers.publishers.review import ReviewRequest, review_candidate


def store_batch(engine, day):
    observed_at = "2026-12-01T12:00:00.000000+00:00"
    quote = f"2026年12月{day}日06:00至12:00"
    with Session(engine) as db, db.begin():
        announcement = db.scalar(select(Announcement))
        if announcement is None:
            db.add(Source(key="demo", name="虚构来源", game="样例", url="https://example.com", region="CN"))
            db.flush()
            announcement = Announcement(source_key="demo", external_id="1", observed_at=observed_at)
            db.add(announcement)
            db.flush()
        revision = AnnouncementRevision(
            announcement_id=announcement.id, digest=day, title="公开样例",
            url="https://example.com/news", body="虚构维护\n" + quote,
            observed_at=observed_at, content_kind="official_article",
        )
        db.add(revision)
        db.flush()
        candidate = {
            "kind": "activity", "title": "模型候选", "title_quote": "虚构维护",
            "start": {"day": f"2026-12-{day}", "clock": "06:00", "year_inferred": False, "quote": quote},
            "end": {"day": f"2026-12-{day}", "clock": "12:00", "year_inferred": False, "quote": quote},
        }
        batch = EventProposalBatch(
            announcement_revision_id=revision.id, extractor="tests", model="tests", created_at=observed_at,
            candidates=[candidate, {**candidate, "start": None, "end": None}, candidate],
        )
        db.add(batch)
        db.flush()
        return batch.id


def test_review_publication_rejects_stale_items_and_preserves_event_identity(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'tracker.db'}")
    command.upgrade(Config("alembic.ini"), "head")
    engine = make_engine()
    monkeypatch.setattr(main, "engine", engine)
    review = ReviewRequest(status="approved", reviewer="tester", kind="version", title="已审核维护")
    rejection = ReviewRequest(status="rejected", reviewer="tester", reason="没有日期")
    month = {"start": "2026-12-01", "end": "2027-01-01"}

    try:
        batch1 = store_batch(engine, "17")
        with TestClient(main.app) as client:
            assert client.get("/events", params=month).json() == []
            with pytest.raises(ValueError, match="缺少.*开始日期"):
                review_candidate(engine, batch1, 2, review)
            rejected = review_candidate(engine, batch1, 2, rejection)
            assert rejected[1] is None
            with pytest.raises(ValueError, match="已有审核决定"):
                review_candidate(engine, batch1, 2, review)
            first = review_candidate(engine, batch1, 1, review)
            assert review_candidate(engine, batch1, 1, review) == first
            event_id = first[1]
            row, = client.get("/events", params=month).json()
            assert (row["id"], row["title"], row["kind"], row["starts_on"], row["starts_at"]) == (
                event_id, "已审核维护", "version", "2026-12-17", "06:00",
            )

            batch2 = store_batch(engine, "18")
            with pytest.raises(ValueError, match="公告已修订"):
                review_candidate(engine, batch1, 3, review)
            row, = client.get("/events", params=month).json()
            assert row["starts_on"] == "2026-12-17"
            replacement = review.model_copy(update={"event_id": event_id})
            assert review_candidate(engine, batch2, 1, replacement)[1] == event_id
            with pytest.raises(ValueError, match="当前公告版本审核发布"):
                review_candidate(engine, batch2, 3, replacement)
            row, = client.get("/events", params=month).json()
            assert (row["id"], row["starts_on"], row["ends_at"]) == (event_id, "2026-12-18", "12:00")
            history = client.get(f"/events/{event_id}/history").json()
            assert [item["starts_on"] for item in history] == ["2026-12-18", "2026-12-17"]
            assert "12月17日" in history[1]["evidence"]["excerpt"]
            assert "12月18日" in history[0]["evidence"]["excerpt"]
        with Session(engine) as db:
            assert db.scalar(select(func.count()).select_from(EventProposalReview)) == 3
            assert db.scalar(select(func.count()).select_from(Event)) == 1
    finally:
        engine.dispose()
