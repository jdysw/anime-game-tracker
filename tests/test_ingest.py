from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apps.api import main
from apps.api.db import make_engine
from apps.api.models import Announcement, AnnouncementRevision, EventRevision, Source
from workers.publishers.ingest import ingest

FIXTURES = Path(__file__).parent / "fixtures"
SOURCE = dict(source_key="demo", source_name="虚构来源", game="星港纪事",
              source_url="https://example.com/demo")


def test_revision_flows_through_public_api(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'tracker.db'}")
    command.upgrade(Config("alembic.ini"), "head")
    engine = make_engine()
    monkeypatch.setattr(main, "engine", engine)

    def collect(name, publish=True):
        return ingest(engine, str(FIXTURES / name), **SOURCE, publish_structured=publish)

    with TestClient(main.app) as client:
        dates = {"start": "2026-12-01", "end": "2027-01-01", "hide_other_activities": "false"}
        assert collect("announcement.xml", publish=False) == {
            "announcements": 1, "events": 0, "rejected": 0,
        }
        assert client.get("/events", params=dates).json() == []
        assert collect("announcement.xml")["events"] == 3
        first = client.get("/events", params=dates).json()
        assert {event["kind"] for event in first} == {"launch", "version", "activity"}
        version = next(event for event in first if event["kind"] == "version")
        assert version["starts_on"] == "2026-12-17"
        assert collect("revised.xml") == {"announcements": 1, "events": 1, "rejected": 0}
        assert collect("revised.xml") == {"announcements": 0, "events": 0, "rejected": 0}

        latest = client.get("/events", params={**dates, "kind": "version"}).json()
        assert [(event["id"], event["starts_on"]) for event in latest] == [
            (version["id"], "2026-12-18"),
        ]
        history = client.get(f"/events/{version['id']}/history").json()
        assert [change["starts_on"] for change in history] == ["2026-12-18", "2026-12-17"]
        assert history[0]["evidence"]["id"] != history[1]["evidence"]["id"]
        assert history[0]["evidence"]["url"] == "https://example.com/demo/announcement"
        assert "2026-12-17" in history[1]["evidence"]["excerpt"]
        assert client.get("/events", params={
            "start": "2027-01-03", "end": "2027-01-04", "hide_other_activities": "false",
        }).json()[0]["kind"] == "activity"

    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(Announcement)) == 1
        revisions = db.scalars(select(AnnouncementRevision).order_by(AnnouncementRevision.id)).all()
        assert ["2026-12-17" in revision.body for revision in revisions] == [True, False]
        assert "2026-12-18" in revisions[1].body
        assert db.scalar(select(func.count()).select_from(EventRevision)) == 4
    engine.dispose()


def test_game_options_include_cn_sources_without_events(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'tracker.db'}")
    command.upgrade(Config("alembic.ini"), "head")
    engine = make_engine()
    monkeypatch.setattr(main, "engine", engine)

    try:
        with Session(engine) as db, db.begin():
            db.add_all([
                Source(key=key, name=key, game=game, region=region, url="https://example.com")
                for key, game, region in (
                    ("source-first", "鸣潮", "CN"),
                    ("source-duplicate", "鸣潮", "CN"),
                    ("source-no-events", "异环", "CN"),
                    ("foreign-source", "海外样例", "JP"),
                )
            ])
        with TestClient(main.app) as client:
            assert client.get("/events", params={"start": "2026-12-01", "end": "2027-01-01"}).json() == []
            assert set(client.get("/games").json()) == {"鸣潮", "异环"}
    finally:
        engine.dispose()
