import logging
from datetime import date, datetime, timedelta, timezone

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from apps.api import main, response_cache
from apps.api.collector_status import collector_status
from apps.api.db import make_engine
from apps.api.models import Announcement, AnnouncementRevision, Event, Source
from apps.api.time_utils import format_utc_iso, utc_now_iso
from workers import collection_runs, tasks
from workers.collectors import gacha_core


class _FakeRedis:
    def __init__(self, *, fail: bool = False):
        self.store: dict[str, bytes] = {}
        self.fail = fail

    def get(self, key: str):
        if self.fail:
            raise ConnectionError("redis down")
        return self.store.get(key)

    def setex(self, key: str, _ttl: int, value: bytes):
        if self.fail:
            raise ConnectionError("redis down")
        self.store[key] = value if isinstance(value, bytes) else str(value).encode("utf-8")

    def incr(self, key: str) -> int:
        if self.fail:
            raise ConnectionError("redis down")
        current = int(self.store.get(key, b"0"))
        nxt = current + 1
        self.store[key] = str(nxt).encode("ascii")
        return nxt


def test_alembic_0014_to_0016_upgrade_backfill_and_downgrade(tmp_path, monkeypatch):
    db_file = tmp_path / "alembic_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "0015")

    engine = make_engine()
    try:
        with engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO sources (key, name, game, url, region) "
                "VALUES ('s1', 'Source', 'Game', 'https://example.invalid', 'CN')"
            ))
            conn.execute(text(
                "INSERT INTO announcements (id, source_key, external_id, observed_at) "
                "VALUES (1, 's1', 'ext-1', '2026-12-01T00:00:00.000000+00:00')"
            ))
            conn.execute(text(
                "INSERT INTO announcement_revisions (id, announcement_id, digest, title, url, body, observed_at) "
                "VALUES (10, 1, 'd1', 'old', 'https://example.invalid/1', 'b1', '2026-12-01T00:00:00.000000+00:00'), "
                "(20, 1, 'd2', 'new', 'https://example.invalid/1', 'b2', '2026-12-02T00:00:00.000000+00:00')"
            ))
    finally:
        engine.dispose()

    command.upgrade(cfg, "head")
    engine = make_engine()
    try:
        inspector = inspect(engine)
        rev_indexes = {idx["name"] for idx in inspector.get_indexes("announcement_revisions")}
        event_indexes = {idx["name"] for idx in inspector.get_indexes("events")}
        ann_indexes = {idx["name"] for idx in inspector.get_indexes("announcements")}
        assert "ix_announcement_revisions_announcement_id_id" in rev_indexes
        assert "ix_events_active_kind_starts_on" in event_indexes
        assert "ix_events_ends_on" in event_indexes
        assert "ix_events_evidence_id" in event_indexes
        assert "ix_announcements_latest_revision_id" in ann_indexes
        assert "kv_snapshots" in set(inspector.get_table_names())

        with engine.connect() as conn:
            assert conn.execute(text("SELECT latest_revision_id FROM announcements WHERE id = 1")).scalar() == 20
            journal_mode = conn.execute(text("PRAGMA journal_mode")).scalar()
            busy_timeout = conn.execute(text("PRAGMA busy_timeout")).scalar()
            assert str(journal_mode).lower() == "wal"
            assert busy_timeout == 5000
    finally:
        engine.dispose()

    command.downgrade(cfg, "0013")
    engine = make_engine()
    try:
        inspector = inspect(engine)
        event_indexes = {idx["name"] for idx in inspector.get_indexes("events")}
        assert "ix_events_active_kind_starts_on" not in event_indexes
        assert "kv_snapshots" not in set(inspector.get_table_names())
    finally:
        engine.dispose()


def test_announcement_latest_revision_id_auto_syncs_on_insert(engine):
    with Session(engine) as db, db.begin():
        db.add(Source(key="sync-cn", name="测试", game="原神", url="https://example.invalid", region="CN"))
        db.flush()
        ann = Announcement(source_key="sync-cn", external_id="e1", observed_at=utc_now_iso())
        db.add(ann)
        db.flush()
        r1 = AnnouncementRevision(
            announcement_id=ann.id, digest="d1", title="t1",
            url="https://example.invalid/1", body="b1", observed_at=utc_now_iso(),
        )
        db.add(r1)
        db.flush()
        r2 = AnnouncementRevision(
            announcement_id=ann.id, digest="d2", title="t2",
            url="https://example.invalid/1", body="b2", observed_at=utc_now_iso(),
        )
        db.add(r2)
        db.flush()
        ann_id, r2_id = ann.id, r2.id

    with Session(engine) as db:
        assert db.get(Announcement, ann_id).latest_revision_id == r2_id


def test_time_utils_formats_consistent_utc_microseconds():
    shanghai = timezone(timedelta(hours=8))
    dt_sh = datetime(2026, 12, 24, 8, 0, 0, tzinfo=shanghai)
    dt_naive = datetime(2026, 12, 24, 0, 0, 0)
    assert format_utc_iso(dt_sh) == "2026-12-24T00:00:00.000000+00:00"
    assert format_utc_iso(dt_naive) == "2026-12-24T00:00:00.000000+00:00"
    now_str = utc_now_iso()
    assert now_str.endswith("+00:00") and "." in now_str


def test_gacha_core_health_persists_to_db_without_shared_files(engine, tmp_path, monkeypatch):
    missing_health = tmp_path / "missing_health.json"
    missing_selfcheck = tmp_path / "missing_selfcheck.json"
    monkeypatch.setattr(gacha_core, "HEALTH_FILE", missing_health)
    monkeypatch.setattr(gacha_core, "SELFCHECK_FILE", missing_selfcheck)

    refresh_payload = {"version": "1.0.0", "games": ["nte"], "health": {"ok": 1}}
    selfcheck_payload = {"version": "1.0.0", "report": {"passed": 1}}
    gacha_core.save_kv_snapshot(engine, gacha_core.HEALTH_SNAPSHOT_KEY, refresh_payload)
    gacha_core.save_kv_snapshot(engine, gacha_core.SELFCHECK_SNAPSHOT_KEY, selfcheck_payload)

    status = collector_status(engine)
    assert status["gacha_core"]["last_refresh"] == refresh_payload
    assert status["gacha_core"]["last_self_check"] == selfcheck_payload


def test_public_response_cache_hit_version_invalidation_and_fail_open(engine, monkeypatch):
    monkeypatch.setattr(main, "engine", engine)
    with Session(engine) as db, db.begin():
        db.add(Source(key="test-cn", name="测试官网", game="原神", url="https://example.invalid/news", region="CN"))
        db.flush()
        db.add(Announcement(id=1, source_key="test-cn", external_id="1", observed_at="2026-12-01"))
        db.flush()
        db.add(AnnouncementRevision(
            id=1, announcement_id=1, digest="d1", title="5.5版本更新说明",
            url="https://example.invalid/news/1", body="版本更新", observed_at="2026-12-01",
        ))
        db.flush()
        db.add(Event(
            id=10, announcement_id=1, event_key="ver-5.5", active=True,
            title="5.5版本更新", kind="version", starts_on=date(2026, 12, 10),
            evidence_id=1,
        ))

    fake = _FakeRedis()
    response_cache.set_cache_client(fake)
    try:
        with TestClient(main.app) as client:
            r1 = client.get("/events/10/detail")
            assert r1.status_code == 200
            assert r1.headers.get("cache-control") == "public, max-age=0, s-maxage=60"
            assert r1.headers.get("x-cache") == "MISS"

            r2 = client.get("/events/10/detail")
            assert r2.status_code == 200
            assert r2.headers.get("x-cache") == "HIT"
            assert r2.json() == r1.json()

            # Bump version invalidates cached response immediately.
            assert response_cache.bump_public_cache_version() == 1
            r3 = client.get("/events/10/detail")
            assert r3.status_code == 200
            assert r3.headers.get("x-cache") == "MISS"

            # Fail-open when Redis is unavailable.
            fake.fail = True
            r4 = client.get("/events/10/detail")
            assert r4.status_code == 200
            assert r4.json()["schedule"]["id"] == 10
    finally:
        response_cache.set_cache_client(None)


def test_worker_engine_reuses_process_engine_and_disposes_on_shutdown(engine, monkeypatch):
    calls = 0

    def fake_make_engine():
        nonlocal calls
        calls += 1
        return engine

    monkeypatch.setattr(tasks, "make_engine", fake_make_engine)
    tasks._init_worker_engine()
    try:
        with tasks._task_engine() as first, tasks._task_engine() as second:
            assert first is engine
            assert second is engine
        assert calls == 1
    finally:
        tasks._shutdown_worker_engine()
    assert tasks._WORKER_ENGINE is None


def test_collect_logs_traceback_on_internal_error(engine, monkeypatch, caplog):
    def boom(*_args, **_kwargs):
        raise RuntimeError("unexpected parser crash")

    monkeypatch.setattr(collection_runs, "ingest", boom)
    run_id = collection_runs.start_run(engine, "test-source", "task-1", 1, "manual")
    assert run_id is not None

    with caplog.at_level(logging.ERROR, logger="workers.collection_runs"):
        try:
            collection_runs.collect(
                engine, run_id, None,
                {"source_key": "test-source", "source_name": "Test", "game": "Test", "source_url": "https://example.invalid"},
                can_retry=False,
            )
        except collection_runs.CollectionFailed as exc:
            assert exc.code == "internal"
        else:
            raise AssertionError("Expected CollectionFailed")

    assert any("unexpected parser crash" in rec.exc_text for rec in caplog.records if rec.exc_text)


def test_game_spec_declarative_policies():
    from apps.api.game_registry import (
        is_story_version_for_game,
        minor_version_name_source,
        should_strip_version_qualifier,
    )

    assert is_story_version_for_game("明日方舟", "version", "SideStory「孤星」") is True
    assert is_story_version_for_game("明日方舟", "version", "主线第15章") is True
    assert is_story_version_for_game("明日方舟", "activity", "SideStory「孤星」") is False
    assert is_story_version_for_game("原神", "version", "主线任务") is False

    assert minor_version_name_source("最终幻想14") == "ffxiv-cn"
    assert minor_version_name_source("原神") is None
    assert should_strip_version_qualifier("最终幻想14") is True
    assert should_strip_version_qualifier("原神") is False


def test_review_registry_dispatch_and_queue_routing(engine):
    import pytest
    from workers.collector_registry import task_queue
    from workers.review_registry import REVIEWERS, register_reviewer, run_reviewer

    for key in (
        "arknights", "endfield", "mihoyo", "genshin", "cn_game",
        "taptap_launches", "bilibili_livestreams", "silverpalace",
        "gacha_core", "promilia", "ffxiv", "sra", "bilibili_dynamics",
    ):
        assert key in REVIEWERS

    called = []
    register_reviewer("_test_dummy", lambda eng, arg: called.append((eng, arg)) or {"ok": arg})
    try:
        assert run_reviewer("_test_dummy", engine, "demo") == {"ok": "demo"}
        assert called == [(engine, "demo")]
    finally:
        REVIEWERS.pop("_test_dummy", None)

    with pytest.raises(KeyError):
        run_reviewer("_nonexistent_reviewer", engine)

    assert task_queue("workers.tasks.run_registered_review", ("arknights",), {}, {}) == {"queue": "review"}


def test_api_and_beat_import_without_heavy_worker_dependencies():
    import subprocess
    import sys

    script = (
        "import sys, apps.api.main, workers.tasks; "
        "heavy = ('crawlee', 'instructor', 'openai', 'boto3', 'botocore', 'PIL', 'rapidocr_onnxruntime', 'onnxruntime'); "
        "loaded = [m for m in sys.modules if any(m == h or m.startswith(h + '.') for h in heavy)]; "
        "assert not loaded, f'Unexpected heavy modules loaded: {loaded}'"
    )
    proc = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


def test_calendar_ics_supports_exclude_game(engine, monkeypatch):
    from datetime import date, timedelta
    from fastapi.testclient import TestClient
    from apps.api import main
    from apps.api.models import Announcement, AnnouncementRevision, Event, Source

    monkeypatch.setattr(main, "engine", engine)
    today = date.today()
    with Session(engine) as db, db.begin():
        for key, game, eid in (("s-a", "原神", 201), ("s-b", "鸣潮", 202)):
            db.add(Source(key=key, name=key, game=game, region="CN", url="https://example.invalid"))
            db.flush()
            ann = Announcement(
                source_key=key, external_id=f"ext-{eid}", official_url="https://example.invalid",
                observed_at="2026-12-20T00:00:00Z",
            )
            db.add(ann)
            db.flush()
            rev = AnnouncementRevision(
                announcement_id=ann.id, url="https://example.invalid", title=f"{game} 2.0版本",
                body="版本更新", digest=f"h-{eid}", observed_at="2026-12-20T00:00:00Z",
            )
            db.add(rev)
            db.flush()
            db.add(Event(
                id=eid, announcement_id=ann.id, evidence_id=rev.id, event_key=f"k-{eid}",
                title=f"{game} 2.0版本「测试」", kind="version",
                starts_on=today + timedelta(days=1), ends_on=today + timedelta(days=30), active=True,
            ))

    with TestClient(main.app) as client:
        all_ics = client.get("/calendar.ics").text
        assert "原神 2.0版本「测试」" in all_ics
        assert "鸣潮 2.0版本「测试」" in all_ics

        filtered_ics = client.get("/calendar.ics", params={"exclude_game": "鸣潮"}).text
        assert "原神 2.0版本「测试」" in filtered_ics
        assert "鸣潮 2.0版本「测试」" not in filtered_ics
