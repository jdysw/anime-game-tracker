from datetime import datetime, timezone

import httpx
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api import main
from apps.api.db import make_engine
from apps.api.models import CollectionRun
from workers import collection_runs, tasks
from workers.collection_status import collection_status

SOURCE = {
    "source_key": "test", "source_name": "Test", "game": "Test",
    "source_url": "https://example.com",
}


@pytest.fixture
def engine(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'tracker.db'}")
    command.upgrade(Config("alembic.ini"), "head")
    instance = make_engine()
    yield instance
    instance.dispose()


def test_scheduled_collection_defaults_to_archive():
    schedule = tasks.scheduled_collections(60)["arknights-cn-archive"]
    assert schedule["schedule"] == 60
    assert schedule["kwargs"]["trigger"] == "scheduled"
    assert not schedule["kwargs"].get("publish_structured")
    assert tasks.scheduled_collections(0) == {}
    with pytest.raises(ValueError):
        tasks.scheduled_collections(59)


def test_bilibili_schedules_spread_over_interval_and_do_not_replay_missed_slots(monkeypatch):
    entries = tasks.scheduled_collections(0, bilibili_dynamics_interval=7200)
    schedules = [entries[key + "-archive"]["schedule"] for key in tasks.BILIBILI_DYNAMIC_KEYS]
    assert [schedule.offset for schedule in schedules] == list(range(0, 7200, 720))
    now = datetime(2026, 12, 10, 0, 24, 1, tzinfo=timezone.utc)
    for schedule in schedules:
        monkeypatch.setattr(schedule, "now", lambda: now)
    earlier = datetime(2026, 12, 9, tzinfo=timezone.utc)
    assert [schedule.offset for schedule in schedules if schedule.is_due(earlier).is_due] == [1440]


def test_bilibili_cooldown_skips_other_dynamic_sources(engine, monkeypatch):
    first, second = tasks.BILIBILI_DYNAMIC_KEYS[:2]
    run = collection_runs.start_run(engine, first, "first", 1, "scheduled")
    collection_runs.finish_run(engine, run, "failed", error_code="http_412")
    monkeypatch.setattr(collection_runs, "ingest", lambda *args, **kwargs: pytest.fail("unexpected request"))
    result = tasks.ingest_feed.apply(
        args=(None,), kwargs={"source_key": second}, task_id="cooldown",
    ).get()
    assert result == {"status": "skipped", "reason": "bilibili_cooldown"}
    with Session(engine) as db:
        assert db.scalar(select(CollectionRun.status).filter_by(task_id="cooldown")) == "skipped"


@pytest.mark.parametrize(("code", "retryable"), [(405, False), (412, False), (429, True)])
def test_http_error_preserves_status_without_request_details(code, retryable):
    request = httpx.Request("GET", "https://example.com/private")
    response = httpx.Response(code, request=request)
    with pytest.raises(httpx.HTTPStatusError) as error:
        response.raise_for_status()
    failure = collection_runs.classify(error.value)
    assert (failure.code, failure.retryable) == (f"http_{code}", retryable)
    assert str(failure) == f"来源返回 HTTP {code}"


def test_queue_attempts_persist_retry_then_success(engine, monkeypatch):
    calls = []

    def collect_once(db, location, **source):
        calls.append(location)
        if len(calls) == 1:
            raise httpx.ReadTimeout("private connection detail")
        return {"announcements": 1, "events": 0, "rejected": 0}

    monkeypatch.setattr(collection_runs, "ingest", collect_once)
    tasks.ingest_feed.apply(args=("test.xml",), kwargs=SOURCE, task_id="test-retry").get()
    with Session(engine) as db:
        rows = db.scalars(select(CollectionRun).order_by(CollectionRun.attempt)).all()
        assert [(row.task_id, row.attempt, row.status, row.error_code) for row in rows] == [
            ("test-retry", 1, "retrying", "network_ReadTimeout"), ("test-retry", 2, "succeeded", None),
        ]
        result = collection_status(db)
        assert result["alerts"] == []
        assert [row["attempt"] for row in result["recent_successes"]] == [2]
    assert len(calls) == 2


def test_exhausted_retries_create_one_active_alert(engine, monkeypatch):
    def offline(*_, **__):
        raise httpx.ReadTimeout("offline")

    monkeypatch.setattr(collection_runs, "ingest", offline)
    tasks.ingest_feed.apply(args=("test.xml",), kwargs=SOURCE, task_id="test-exhausted").get(propagate=False)
    with Session(engine) as db:
        result = collection_status(db)
        assert [row["status"] for row in result["runs"]] == ["failed", "retrying", "retrying", "retrying"]
        alert, = result["alerts"]
        assert (alert["attempt"], alert["error_code"]) == (4, "network_ReadTimeout")
        assert result["recent_successes"] == []


def test_failure_alert_clears_after_recovery_and_requires_admin(engine, monkeypatch):
    monkeypatch.setattr(main, "engine", engine)
    token = "test-only-admin-token-012345"
    monkeypatch.setenv("TRACKER_ADMIN_USER", "operator")
    monkeypatch.setenv("TRACKER_ADMIN_TOKEN", token)
    run = collection_runs.start_run(engine, "test", "first", 1, "manual")
    assert collection_runs.start_run(engine, "test", "overlap", 1, "scheduled") is None

    def missing(*_, **__):
        raise FileNotFoundError("private/connection/password")

    monkeypatch.setattr(collection_runs, "ingest", missing)
    with pytest.raises(collection_runs.CollectionFailed) as failure:
        collection_runs.collect(engine, run, "missing.xml", SOURCE, can_retry=True)
    assert not failure.value.retryable
    headers = {"Authorization": f"Bearer {token}"}
    with TestClient(main.app) as client:
        assert client.get("/admin/collection").status_code == 401
        response = client.get("/admin/collection", headers=headers)
        data = response.json()
        assert response.headers["cache-control"] == "no-store"
        assert data["alerts"][0]["error_code"] == "file_missing"
        assert "private" not in response.text
        assert any(row["status"] == "skipped" for row in data["runs"])
        later = collection_runs.start_run(engine, "test", "next", 1, "scheduled")
        collection_runs.finish_run(engine, later, "succeeded", counts={"announcements": 0})
        recovered = client.get("/admin/collection", headers=headers).json()
        assert recovered["alerts"] == []
        assert [row["id"] for row in recovered["recent_successes"]] == [later]
        assert any(row["status"] == "failed" for row in recovered["runs"])


def test_expired_running_and_missing_retry_are_reported(engine):
    old = collection_runs.timestamp(datetime.now(timezone.utc) - 2 * collection_runs.RUN_TIMEOUT)
    with Session(engine) as db, db.begin():
        db.add_all([
            CollectionRun(task_id="old", attempt=1, source_key="run", trigger="scheduled",
                          started_at=old, status="running"),
            CollectionRun(task_id="waiting", attempt=1, source_key="retry", trigger="queued",
                          started_at=old, finished_at=old, status="retrying"),
        ])
    with Session(engine) as db:
        assert {row["source_key"] for row in collection_status(db)["alerts"]} == {"run", "retry"}
    assert collection_runs.start_run(engine, "run", "new", 1, "scheduled") is not None
    with Session(engine) as db:
        assert db.scalar(select(CollectionRun.status).filter_by(task_id="old")) == "interrupted"


def test_collection_history_pages_preserve_errors_and_partial_success(engine):
    with Session(engine) as db, db.begin():
        db.add_all([
            CollectionRun(id=i, task_id=f"run-{i}", attempt=1, source_key="test", trigger="scheduled",
                          started_at="2026-12-10T00:00:00+00:00", status="failed" if i == 1 else "succeeded",
                          error_code="http_302" if i == 1 else None,
                          counts={"skipped_articles": [{"url": "https://www.sina.cn/news/detail/2.html",
                                                       "reason": "HTTP 302"}]} if i == 2 else None)
            for i in range(1, 33)
        ])
    with Session(engine) as db:
        recent = collection_status(db)
        older = collection_status(db, before=recent["next_before"])
        assert [row["id"] for row in recent["runs"]] == list(range(32, 2, -1))
        assert [row["id"] for row in older["runs"]] == [2, 1]
        assert older["runs"][0]["counts"]["skipped_articles"][0]["reason"] == "HTTP 302"
        assert older["runs"][1]["error_message"] == "来源返回 HTTP 302"
        assert older["next_before"] is None
        assert older["alerts"] == []
def test_paused_source_keeps_history_without_active_alerts(engine, monkeypatch):
    source = "taptap-cn-launches"
    monkeypatch.setenv("TRACKER_PAUSED_COLLECTION_SOURCES", source + ", community-nte-taptap")
    run = collection_runs.start_run(engine, source, "old-taptap", 1, "scheduled")
    collection_runs.finish_run(engine, run, "failed", error_code="http_405")
    with Session(engine) as db:
        status = collection_status(db)
    assert status["alerts"] == []
    assert status["runs"][0]["error_code"] == "http_405"
    assert source in status["paused_sources"]
    result = tasks.ingest_feed.apply(
        args=(None,), kwargs={"source_key": source, "trigger": "scheduled"}, task_id="previously-queued",
    ).get()
    assert result == {"status": "skipped", "reason": "source_paused"}
