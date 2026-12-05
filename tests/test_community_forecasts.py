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
    monkeypatch.setattr(community_forecasts.httpx, "AsyncClient",
                        lambda **kwargs: real_client(transport=httpx.MockTransport(handle), **kwargs))


def test_community_task_is_scheduled_and_snapshot_revises_without_formal_events(tmp_path, monkeypatch):
    schedule = scheduled_collections(0, community_forecast_interval=7200)
    assert set(schedule) == {feed.key + "-archive" for feed in (TAPTAP, WUWA_BUILD)}
    assert all(row["task"] == "workers.tasks.ingest_feed" and row["schedule"] == 7200 for row in schedule.values())
    engine = create_engine(f"sqlite:///{tmp_path / 'community.db'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)
    pages = [(200, taptap_post(17)), (200, taptap_post(17)), (200, taptap_post(18)),
             (503, "temporarily unavailable"), (200, "<p>layout changed</p>"), (410, "gone")]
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
