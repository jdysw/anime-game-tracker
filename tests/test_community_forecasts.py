from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from apps.api import main
from apps.api.community_forecasts import TAPTAP, WUWA_BUILD
from apps.api.db import Base
from apps.api.models import Announcement, AnnouncementRevision, Event, Source
from workers.collectors import community_forecasts
from workers.publishers.ingest import ingest
from workers.tasks import scheduled_collections


TODAY = date(2026, 12, 5)


def taptap_post(day):
    return (
        '<h1 class="moment-head__title">异环 1.6版本前瞻</h1>'
        '<div class="moment-detail__main-inner">'
        '<p class="tap-rich-content__row">一、前瞻直播</p>'
        '<p class="tap-rich-content__row">前瞻时间：12月9日</p>'
        '<p class="tap-rich-content__row">二、卡池预测</p>'
        f'<p class="tap-rich-content__row">①上半：妮夏，时间预估2026.12.{day}-2027.01.07。</p>'
        '<p class="tap-rich-content__row">②下半：绘莉，时间预估2027.01.07-2027.01.28。</p>'
        '</div>'
    )


def use_feed(monkeypatch, feed, pages):
    def handle(request):
        assert str(request.url) == feed.url
        status, html = pages.pop(0)
        return httpx.Response(status, text=html)

    real_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient",
                        lambda **kwargs: real_client(transport=httpx.MockTransport(handle), **kwargs))


def test_community_task_is_scheduled_and_snapshot_revises_without_formal_events(tmp_path, monkeypatch):
    schedule = scheduled_collections(0, community_forecast_interval=7200)
    assert set(schedule) == {feed.key + "-archive" for feed in (TAPTAP, WUWA_BUILD)}
    assert all(row["task"] == "workers.tasks.ingest_feed" and row["schedule"] == 7200 for row in schedule.values())
    engine = create_engine(f"sqlite:///{tmp_path / 'community.db'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)
    pages = [(200, taptap_post(17)), (200, taptap_post(17)), (200, taptap_post(18)),
             (503, "temporarily unavailable"), (503, "temporarily unavailable"),
             (200, "<p>layout changed</p>"), (410, "gone")]
    use_feed(monkeypatch, TAPTAP, pages)
    with TestClient(main.app) as client:
        def nte():
            return [item for item in client.get("/schedule-previews", params={"as_of": TODAY.isoformat()}).json()
                    if item["game"] == TAPTAP.game]

        assert len(nte()) == 3
        assert ingest(engine, None, **TAPTAP.source)["announcements"] == 1
        assert all(row["source_checked_at"] and row["status"] == "forecast" for row in nte())
        assert ingest(engine, None, **TAPTAP.source)["announcements"] == 0
        assert ingest(engine, None, **TAPTAP.source)["announcements"] == 1
        current = {item["id"]: item for item in nte()}
        assert current["nte-nitsa"]["estimated_on"] == "2026-12-18"
        assert current["version-nte-16"]["estimated_on"] == "2026-12-18"
        assert current["nte-hotori"]["estimated_on"] == "2026-12-18"
        assert "下半日期待公布" in current["nte-hotori"]["estimate"]
        for error in (httpx.HTTPStatusError, community_forecasts.ArchiveUnavailable):
            with pytest.raises(error):
                ingest(engine, None, **TAPTAP.source)
            assert {item["id"]: item for item in nte()} == current
        assert ingest(engine, None, **TAPTAP.source)["announcements"] == 1
        assert nte() == []
        assert client.get("/events", params={"start": "2026-12-05"}).json() == []
    with Session(engine) as db:
        revisions = list(db.scalars(select(AnnouncementRevision).order_by(AnnouncementRevision.id)))
    assert len(revisions) == 3
    assert "2026.12.17" in revisions[0].body and "2026.12.18" in revisions[1].body
    engine.dispose()


def test_moving_feed_discovers_new_slot_and_official_record_supersedes_it(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'wuwaforecast.db'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)
    use_feed(monkeypatch, WUWA_BUILD, [(200, """
        <section><p>Upcoming Banners</p>
          <a href="/resonators/lucielle"><span>V4.1 · Phase 2</span>
          <p>Expected second limited banner of Version 4.1. Lucielle is expected to debut.</p>
          <span>JAN 20, 10:00 UTC+8</span></a>
          <a href="/resonators/unknown"><span>V4.1 · Phase 2</span>
          <p>Expected second limited banner of Version 4.1. Rumored character.</p>
          <span>JAN 20, 10:00 UTC+8</span></a>
        </section>
    """)])
    assert ingest(engine, None, **WUWA_BUILD.source)["announcements"] == 1
    with TestClient(main.app) as client:
        params = {"as_of": TODAY.isoformat(), "kind": "banner"}

        def wuwa():
            return [item for item in client.get("/schedule-previews", params=params).json()
                    if item["game"] == WUWA_BUILD.game]

        slot, = wuwa()
        assert (slot["version"], slot["url"], slot["estimated_on"], slot["starts_at"]) == (
            "4.1", WUWA_BUILD.url, "2027-01-20", None,
        )
        with Session(engine) as db, db.begin():
            db.add(Source(key="wuwa-cn", game="鸣潮", name="鸣潮官网", url="https://example.test", region="CN"))
            db.flush()
            notice = Announcement(source_key="wuwa-cn", external_id="notice", observed_at="2026-12-05")
            db.add(notice)
            db.flush()
            title = "4.1版本「露希尔」角色活动唤取"
            revision = AnnouncementRevision(announcement_id=notice.id, digest="notice", title=title, body="",
                                            url="https://example.test/official", observed_at="2026-12-05")
            db.add(revision)
            db.flush()
            db.add(Event(announcement_id=notice.id, evidence_id=revision.id, event_key="1", title=title,
                         kind="activity", starts_on=date(2027, 1, 22), starts_at="11:00", active=True))
        slot, = wuwa()
        assert (slot["status"], slot["url"], slot["estimated_on"], slot["starts_on"], slot["source_checked_at"]) == (
            "confirmed", "https://example.test/official", None, "2027-01-22", None,
        )
    engine.dispose()


def test_unmapped_slug_enters_pending_and_admin_approval_publishes_it(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'pending.db'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setenv("TRACKER_ADMIN_TOKEN", "x" * 32)
    monkeypatch.setenv("TRACKER_ADMIN_USER", "tester")
    headers = {"Authorization": "Bearer " + "x" * 32}

    use_feed(monkeypatch, WUWA_BUILD, [(200, """
        <section><p>Upcoming Banners</p>
          <a href="/resonators/mystery-hero"><span>V4.1 · Phase 1</span>
          <p>Expected first limited banner of Version 4.1. Mystery Hero debuts.</p>
          <span>JAN 10, 10:00 UTC+8</span></a>
        </section>
    """)])
    assert ingest(engine, None, **WUWA_BUILD.source)["announcements"] == 1

    with TestClient(main.app) as client:
        # Pending item is not yet public, but is reported in /health/collectors and /admin/forecasts
        public = [item for item in client.get("/schedule-previews", params={"as_of": TODAY.isoformat()}).json()
                  if item["game"] == WUWA_BUILD.game and item["kind"] == "banner"]
        assert public == []

        health = client.get("/health/collectors").json()["sources"]
        wuwa_health = next(item for item in health if item["source_key"] == WUWA_BUILD.key)
        assert wuwa_health["pending_count"] == 1

        admin_list = client.get("/admin/forecasts", headers=headers).json()
        assert admin_list["pending_count"] == 1
        cand = admin_list["items"][0]
        assert cand["raw_slug"] == "mystery-hero" and cand["status"] == "pending"

        # Approve with Chinese name -> immediately appears in /schedule-previews
        res = client.post("/admin/forecasts/decision", headers=headers, json={
            "candidate_key": cand["candidate_key"],
            "source_key": cand["source_key"],
            "game": cand["game"],
            "version": cand["version"],
            "phase": cand["phase"],
            "kind": cand["kind"],
            "raw_slug": cand["raw_slug"],
            "status": "approved",
            "title": "神秘新角色",
            "aliases": ["神秘新角色", "Mystery Hero"],
        })
        assert res.status_code == 200
        public = [item for item in client.get("/schedule-previews", params={"as_of": TODAY.isoformat()}).json()
                  if item["game"] == WUWA_BUILD.game and item["kind"] == "banner"]
        assert len(public) == 1
        assert public[0]["title"] == "神秘新角色" and public[0]["estimated_on"] == "2027-01-10"

        # Ignore -> removed from /schedule-previews
        res = client.post("/admin/forecasts/decision", headers=headers, json={
            "candidate_key": cand["candidate_key"],
            "source_key": cand["source_key"],
            "game": cand["game"],
            "version": cand["version"],
            "phase": cand["phase"],
            "kind": cand["kind"],
            "raw_slug": cand["raw_slug"],
            "status": "ignored",
        })
        assert res.status_code == 200
        public = [item for item in client.get("/schedule-previews", params={"as_of": TODAY.isoformat()}).json()
                  if item["game"] == WUWA_BUILD.game and item["kind"] == "banner"]
        assert public == []
    engine.dispose()


def test_version_cycle_estimator_projects_next_version_and_yields_to_official(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'cycles.db'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)

    with Session(engine) as db, db.begin():
        db.add(Source(key="zzz-cn", game="绝区零", name="绝区零官网", url="https://zzz.mihoyo.com", region="CN"))
        db.add(Announcement(id=1, source_key="zzz-cn", external_id="v34", observed_at="2026-12-02",
                            official_url="https://zzz.mihoyo.com/news/34"))
        db.flush()
        db.add(AnnouncementRevision(id=1, announcement_id=1, digest="v34", title="3.4版本更新说明",
                                    body="", url="https://zzz.mihoyo.com/news/34", observed_at="2026-12-02"))
        db.flush()
        db.add(Event(announcement_id=1, evidence_id=1, event_key="v34", title="3.4版本更新说明",
                     kind="version", starts_on=date(2026, 12, 2), active=True))

    with TestClient(main.app) as client:
        previews = [item for item in client.get("/schedule-previews", params={"as_of": "2026-12-05"}).json()
                    if item["game"] == "绝区零" and item["kind"] == "version"]
        assert len(previews) == 1
        assert previews[0]["version"] == "3.5"
        assert previews[0]["estimated_on"] == "2027-01-13"
        assert previews[0]["source"] == "版本周期推算"

        # Once official 3.5 version event is published, cycle estimate steps aside
        with Session(engine) as db, db.begin():
            db.add(Announcement(id=2, source_key="zzz-cn", external_id="v35", observed_at="2027-01-05",
                                official_url="https://zzz.mihoyo.com/news/35"))
            db.flush()
            db.add(AnnouncementRevision(id=2, announcement_id=2, digest="v35", title="3.5版本更新说明",
                                        body="", url="https://zzz.mihoyo.com/news/35", observed_at="2027-01-05"))
            db.flush()
            db.add(Event(announcement_id=2, evidence_id=2, event_key="v35", title="3.5版本更新说明",
                         kind="version", starts_on=date(2027, 1, 14), active=True))

        after = [item for item in client.get("/schedule-previews", params={"as_of": "2026-12-05"}).json()
                 if item["game"] == "绝区零" and item["kind"] == "version"]
        assert after == []
    engine.dispose()
def test_official_archive_only_matches_same_pool_phase_and_survives_preview_expiry(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'archive.db'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setenv("TRACKER_ADMIN_TOKEN", "x" * 32)
    monkeypatch.setenv("TRACKER_ADMIN_USER", "tester")
    use_feed(monkeypatch, TAPTAP, [(200, taptap_post(17))])
    assert ingest(engine, None, **TAPTAP.source)["announcements"] == 1
    preview = {"game": "异环", "version": "1.6", "kind": "banner", "title": "「流彩理论」限定棋盘 · 妮夏",
               "phase": "上半", "status": "confirmed", "pool_type": "role", "event_id": 183,
               "url": "https://t.bilibili.com/1279812467280576535"}
    headers = {"Authorization": "Bearer " + "x" * 32}
    with TestClient(main.app) as client:
        monkeypatch.setattr(main, "upcoming_previews", lambda: [{**preview, "pool_type": "weapon"}])
        assert all(row["status"] != "superseded" for row in client.get("/admin/forecasts", headers=headers).json()["items"])
        monkeypatch.setattr(main, "upcoming_previews", lambda: [preview])
        items = client.get("/admin/forecasts", headers=headers).json()["items"]
        row, = [item for item in items if item["status"] == "superseded"]
        assert row["official"]["event_id"] == 183
        assert any("绘莉" in item["title"] and item["status"] != "superseded" for item in items)
        monkeypatch.setattr(main, "upcoming_previews", lambda: [])
        assert any(item["status"] == "superseded" for item in client.get("/admin/forecasts", headers=headers).json()["items"])
