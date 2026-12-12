import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from apps.api import main
from apps.api.db import Base
from apps.api.models import (
    Announcement,
    AnnouncementRevision,
    CollectionRun,
    EventProposalBatch,
    EventRevision,
    Source,
)
from apps.api.public_schema import Schedule


@pytest.fixture(params=["sqlite", "postgresql"])
def release_db(request, tmp_path, monkeypatch):
    schema = None
    owner = None
    if request.param == "postgresql":
        url = os.getenv("TRACKER_TEST_POSTGRES_URL")
        if not url:
            pytest.skip("TRACKER_TEST_POSTGRES_URL is not set")
        schema = "tracker_test_" + uuid4().hex
        owner = create_engine(url)
        with owner.begin() as conn:
            conn.execute(text(f"CREATE SCHEMA {schema}"))
        engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
    else:
        engine = create_engine(f"sqlite:///{tmp_path / 'release.db'}")
    try:
        Base.metadata.create_all(engine)
        monkeypatch.setattr(main, "engine", engine)
        yield engine
    finally:
        engine.dispose()
        if owner is not None:
            with owner.begin() as conn:
                conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
            owner.dispose()


def test_release_contract(release_db, monkeypatch):
    now = datetime.now(timezone.utc)
    day = (now + timedelta(days=4)).date()
    token = "acceptance-only-secret-0123456"
    monkeypatch.setenv("TRACKER_ADMIN_USER", "acceptance")
    monkeypatch.setenv("TRACKER_ADMIN_TOKEN", token)
    headers = {"Authorization": "Bearer " + token}
    with Session(release_db) as db, db.begin():
        db.add(CollectionRun(task_id="discovery", source_key="launch-discovery-cn", trigger="scheduled",
                             attempt=1, status="succeeded", started_at=now.isoformat(),
                             counts={"launch_leads": [{"game_id": "42", "name": "测试游戏"}]}))
        db.add_all(CollectionRun(task_id=f"job-{i}", source_key="test", trigger="scheduled",
                                 attempt=1, status="failed", started_at=now.isoformat(), error_code="http_302")
                   for i in range(32))

    def launch_payload(day):
        quote = f"游戏将于{day.year}年{day.month}月{day.day}日正式开服"
        return {"game": "测试游戏", "official_url": "https://example.test/announcement",
                "evidence": quote, "start": {"day": day.isoformat(), "quote": quote, "year_inferred": False}}

    with TestClient(main.app) as client:
        first = client.get("/admin/collection", headers=headers).json()
        assert len(first["runs"]) == 30
        history = client.get("/admin/collection", params={"before": first["next_before"]}, headers=headers).json()
        assert len(history["runs"]) == 3
        assert history["runs"][0]["error_code"] == "http_302"
        path = "/admin/launch-leads/42/publish"
        assert client.post(path, json=launch_payload(day)).status_code == 401
        created = client.post(path, json=launch_payload(day), headers=headers)
        assert created.status_code == 200, created.text
        event_id = created.json()["event_id"]
        start = day - timedelta(days=150)
        limited = client.get("/events", params={"start": start, "end": start + timedelta(days=30)})
        assert limited.status_code == 200 and not limited.json()
        response = client.get("/events", params={"start": start.isoformat(), "all_future": True})
        assert "s-maxage=60" in response.headers["cache-control"]
        assert response.headers["server-timing"].startswith("api;dur=")
        assert any(Schedule.model_validate(row).id == event_id for row in response.json())
        invalid = client.get("/events", params={"start": day, "end": day + timedelta(days=101)})
        assert invalid.status_code == 422 and "cache-control" not in invalid.headers
        assert "public" not in created.headers.get("cache-control", "")
        from workers.quality import quality_issues
        with Session(release_db) as session:
            assert not any(key == "events" for key, _ in quality_issues(session, now))
        amended = client.post(path, json=launch_payload(day + timedelta(days=1)), headers=headers)
        assert amended.status_code == 200, amended.text
        assert amended.json()["event_id"] == event_id
        assert client.post(path, json=launch_payload(day + timedelta(days=1)), headers=headers).json() == amended.json()
        with Session(release_db) as db, db.begin():
            last = db.scalar(select(EventRevision).where(EventRevision.event_id == event_id)
                             .order_by(EventRevision.id.desc()).limit(1))
            db.add(EventRevision(event_id=event_id, evidence_id=last.evidence_id, active=last.active,
                                 title=last.title, kind=last.kind, starts_on=last.starts_on,
                                 ends_on=last.ends_on, starts_at=last.starts_at, ends_at=last.ends_at,
                                 evidence_excerpt=last.evidence_excerpt))
            db.add(Source(key="second-source", name="第二来源", game="测试游戏", url="https://example.test", region="CN"))
            db.flush()
            announcement = Announcement(source_key="second-source", external_id="official", observed_at=now.isoformat())
            db.add(announcement)
            db.flush()
            date_quote = launch_payload(day + timedelta(days=1))["evidence"]
            revision = AnnouncementRevision(announcement_id=announcement.id, digest="acceptance",
                                            title="测试游戏开服", body=date_quote, url="https://example.test/second",
                                            observed_at=now.isoformat(), content_kind="official_article")
            db.add(revision)
            db.flush()
            candidate = {"kind": "launch", "title": revision.title, "title_quote": revision.title,
                         "start": None, "end": None}
            batch = EventProposalBatch(announcement_revision_id=revision.id, model="test", extractor="test",
                                       created_at=now.isoformat(), candidates=[candidate, candidate])
            db.add(batch)
            db.flush()
            decision_path = f"/admin/batches/{batch.id}/candidates"
        candidates = client.get(decision_path.removesuffix("/candidates"), headers=headers).json()["candidates"]
        rejected = client.post(decision_path + "/1/decision", headers=headers,
                               json={"status": "rejected", "reason": "重复候选", "fingerprint": candidates[0]["fingerprint"]})
        assert rejected.status_code == 200 and rejected.json()["candidates"][0]["review"]["reviewer"] == "acceptance"
        linked = client.post(decision_path + "/2/decision", headers=headers, json={
            "fingerprint": candidates[1]["fingerprint"],
            "status": "approved", "reason": "关联官方证据", "link_event_id": event_id,
            "schedule": {"start": launch_payload(day + timedelta(days=1))["start"]},
        })
        assert linked.status_code == 200, linked.text
        assert linked.json()["candidates"][1]["review"]["linked"]
        assert client.get("/games").json() == []
        assert len(client.get(f"/events/{event_id}/history").json()) == 2
        calendar = client.get("/calendar.ics", params={"game": "测试游戏", "kind": "launch"})
        assert calendar.status_code == 200
        assert f"UID:event-{event_id}@games.zhixia.uk" in calendar.text
        assert "DTSTART;VALUE=DATE:" + (day + timedelta(days=1)).strftime("%Y%m%d") in calendar.text
        assert "BEGIN:VEVENT" not in client.get("/calendar.ics", params={"kind": "banner"}).text
        assert client.get("/calendar.ics", params={"include_previews": "true"}).status_code == 200
        rows = client.get("/admin/coverage", headers=headers).json()
        game = next(row for row in rows if row["game"] == "测试游戏")
        assert game["types"]["launch"]["event_id"] == event_id
        assert game["types"]["version"] == {"state": "missing"}


def test_version_audit_reports_untaken_official_schedule(release_db, monkeypatch):
    now = datetime.now(timezone.utc)
    observed = now.isoformat()
    day = (now + timedelta(days=4)).date()
    token = "acceptance-only-secret-0123456"
    monkeypatch.setenv("TRACKER_ADMIN_USER", "acceptance")
    monkeypatch.setenv("TRACKER_ADMIN_TOKEN", token)
    body = f"《异环》1.6版本将于{day.year}年{day.month}月{day.day}日版本更新后开启！"
    with Session(release_db) as db, db.begin():
        db.add(Source(key="nte-cn", game="异环", name="异环官网", url="https://example.test", region="CN"))
        db.flush()
        announcement = Announcement(source_key="nte-cn", external_id="audit", observed_at=observed)
        db.add(announcement)
        db.flush()
        db.add(AnnouncementRevision(announcement_id=announcement.id, digest="audit", title="1.6版本前瞻回顾",
                                    url="https://example.test/audit", body=body, observed_at=observed))
    with TestClient(main.app) as client:
        assert client.get("/admin/version-audit").status_code == 401
        response = client.get("/admin/version-audit", headers={"Authorization": "Bearer " + token})
        assert response.status_code == 200
        row, = response.json()
        assert (row["status"], row["day"], row["source_url"]) == (
            "unextracted", day.isoformat(), "https://example.test/audit",
        )
