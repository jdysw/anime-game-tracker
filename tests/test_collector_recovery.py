import asyncio
import subprocess
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from apps.api.collector_status import collector_status
from apps.api.db import Base
from apps.api.models import CollectionRun, Event, EventRevision
from workers.collection_runs import CollectionFailed, classify, collect, start_run
from workers.collectors import bilibili_livestreams as bili, gacha_core, wuwa
from workers.collectors.launch_calendar import parse_17173_leads
from workers.collectors.official_pages import ArchiveUnavailable
from workers.livestream_review import run_bilibili_livestream_review
from workers.quality import quality_issues
from workers.reservation_status import missing_reservations, withdraw_reservation


@pytest.fixture
def engine(monkeypatch):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    monkeypatch.delenv("TRACKER_PAUSED_COLLECTION_SOURCES", raising=False)
    yield engine
    engine.dispose()


def run(engine, source):
    run_id = start_run(engine, source["source_key"], str(uuid4()), 1, "scheduled")
    collect(engine, run_id, None, source, can_retry=True)
    with Session(engine) as db:
        return db.get(CollectionRun, run_id)


def test_partial_account_failure_is_visible_and_retries_only_failed(engine, monkeypatch):
    calls = Counter()
    uid = bili.OFFICIAL_BILIBILI_ACCOUNTS[0][1]

    async def fetch(*args, params, **kwargs):
        account = params["vmid"]
        calls[account] += 1
        if account != uid:
            raise ArchiveUnavailable("offline")
        return {"code": 0, "data": []}

    monkeypatch.setattr(bili, "fetch_json", fetch)
    result = run(engine, bili.BILIBILI_LIVESTREAM_SOURCE)
    assert result.status == "partial" and calls[uid] == 1
    assert len(calls) == len(bili.OFFICIAL_BILIBILI_ACCOUNTS)
    assert all(n == 2 for account, n in calls.items() if account != uid)
    with Session(engine) as db:
        assert (result.source_key, "partial") in quality_issues(db, datetime.now(timezone.utc))
    health = {s["source_key"]: s for s in collector_status(engine)["sources"]}
    assert health[result.source_key]["components"][str(uid)]["last_success_at"]
    assert health["launch-discovery-cn"]["status"] == "never"


def test_invalid_menu_and_broken_wiki_fail_but_one_working_source_survives(engine, monkeypatch):
    async def fetch(client, method, url, **kwargs):
        if method == "POST":
            raise ArchiveUnavailable("offline")
        if url.endswith("/MainMenu.json"):
            return menu
        return {"articleId": 1, "articleTitle": "公告", "articleContent": "<p>内容</p>"}

    monkeypatch.setattr(wuwa, "fetch_json", fetch)
    menu = {"unexpected": []}
    with pytest.raises(CollectionFailed) as exc:
        run(engine, wuwa.WUWA_SOURCE)
    assert exc.value.retryable
    menu = {"article": [{"articleId": 1}]}
    result = run(engine, wuwa.WUWA_SOURCE)
    assert result.status == "partial" and result.counts["announcements"] == 1
    assert result.counts["components"] == {"official": "ok", "wiki": "failed"}


def test_gacha_down_stale_and_atomic_report(engine, tmp_path, monkeypatch):
    monkeypatch.setenv("TRACKER_GACHA_CORE_GAMES", "nte")
    monkeypatch.setattr(gacha_core, "DATA_DIR", tmp_path)
    monkeypatch.setattr(gacha_core, "HEALTH_FILE", tmp_path / "health.json")
    payload = {"games": {"nte": {}}, "health": {"down": 1}}
    monkeypatch.setattr(gacha_core, "run_gacha_core_bridge", lambda *args, **kwargs: payload)
    with pytest.raises(CollectionFailed) as exc:
        run(engine, gacha_core.GACHA_CORE_SOURCE)
    assert exc.value.retryable
    payload["health"] = {"details": {"nte": {"gachaStale": True}}}
    result = run(engine, gacha_core.GACHA_CORE_SOURCE)
    assert result.status == "stale"
    assert result.counts["components"] == {"nte/gacha": "stale", "nte/event": "ok"}
    assert gacha_core.load_gacha_core_health()["last_refresh"]["health"] == payload["health"]
    assert classify(subprocess.TimeoutExpired("node", 90)).retryable


def test_reservations_missing_only_after_success_and_restore_on_return(engine, monkeypatch):
    now = datetime.now(timezone.utc)
    uid = bili.OFFICIAL_BILIBILI_ACCOUNTS[0][1]
    entry = {"type": 2, "sid": 123, "name": "版本前瞻直播",
             "live_plan_start_time": int((now + timedelta(days=5)).timestamp())}
    data = [entry]

    async def fetch(*args, params, **kwargs):
        if params["vmid"] == uid and data is None:
            raise ArchiveUnavailable("offline")
        return {"code": 0, "data": data if params["vmid"] == uid else []}

    monkeypatch.setattr(bili, "fetch_json", fetch)
    source = bili.BILIBILI_LIVESTREAM_SOURCE
    for _ in range(2):
        run(engine, source)
        run_bilibili_livestream_review(engine)
        entry["live_plan_start_time"] += 86400
    entry["live_plan_start_time"] -= 86400
    with Session(engine) as db:
        event = db.scalars(select(Event)).one()
        assert event.starts_on == (now + timedelta(days=6, hours=8)).date()
    data = None
    run(engine, source)
    data = []
    for i in range(3):
        result = run(engine, source)
        with Session(engine) as db, db.begin():
            db.get(CollectionRun, result.id).started_at = (now + timedelta(minutes=5 + i * 31)).isoformat()
            rows = missing_reservations(db)
            assert len(rows) == int(i == 2)
    with Session(engine) as db, db.begin():
        with pytest.raises(ValueError):
            withdraw_reservation(db, event.id, "old", "admin")
        withdraw_reservation(db, event.id, rows[0]["observed_at"], "admin")
    run_bilibili_livestream_review(engine)
    with Session(engine) as db:
        assert not db.get(Event, event.id).active
    data = [entry]
    run(engine, source)
    run_bilibili_livestream_review(engine)
    with Session(engine) as db:
        assert db.scalars(select(Event)).one().active
        assert list(db.scalars(select(EventRevision.active).order_by(EventRevision.id)))[-2:] == [False, True]


def test_17173_leads_exclude_updates_and_handle_new_year():
    row = """<tr data-url="https://newgame.17173.com/game-info-12345.html"><td class="date">1/15</td>
        <td class="game-info"><span class="name">无限大</span></td><td class="status">公测</td></tr>"""
    page = '<table class="game-list">' + row + row.replace("公测", "新版本").replace("12345", "321") + "</table>"
    lead, = parse_17173_leads(page, date(2026, 12, 12))
    assert "2027-01-15" in lead["hint"] and len(lead["game_id"]) == 20


def test_taptap_invalid_page_fails_and_enters_cooldown(engine, monkeypatch):
    from workers import tasks
    from workers.collectors import taptap_launches as tap
    from workers.collectors.official_pages import PageUnavailable

    source = tap.TAPTAP_LAUNCH_SOURCE
    fetch = AsyncMock(return_value="<html><title>unavailable</title></html>")
    monkeypatch.setattr(tap, "fetch_text", fetch)
    with pytest.raises(CollectionFailed) as exc:
        run(engine, source)
    assert exc.value.code == "page_unavailable" and not exc.value.retryable
    monkeypatch.setattr(tasks, "make_engine", lambda: engine)
    monkeypatch.setattr(engine, "dispose", lambda: None)
    response = tasks.ingest_feed.run(None, trigger="scheduled", **source)
    assert response["reason"] == "page_cooldown" and fetch.await_count == 1
    with pytest.raises(PageUnavailable):
        tap.parse_taptap_upcoming_html('<script id="__NUXT_DATA__">[]</script>')


def test_quality_distinguishes_empty_parsing_from_unchanged_archives(engine):
    now = datetime.now(timezone.utc)
    key = wuwa.WUWA_SOURCE["source_key"]
    with Session(engine) as db, db.begin():
        for i in range(12):
            stamp = (now - timedelta(minutes=12 - i)).isoformat()
            db.add(CollectionRun(task_id=str(i), attempt=1, source_key=key, trigger="scheduled",
                                 status="succeeded", started_at=stamp, finished_at=stamp,
                                 counts={"announcements": 0, "parsed": 10 if i < 9 else 0}))
            if i == 8:
                assert not [issue for issue in quality_issues(db, now) if issue[0] == key]
        assert (key, "empty_results") in quality_issues(db, now)
