from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from apps.api import main
from apps.api.db import Base
from apps.api.models import Announcement, AnnouncementRevision, Event, Source
from workers.collectors import silverpalace
from workers.collectors.items import CollectedAnnouncement
from workers.publishers.ingest import ingest
from workers.silverpalace_banner_review import review_silverpalace_banners


def test_preview_replaces_title_schedule_and_link_from_verified_source(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'preview.db'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)
    params = {"as_of": "2026-12-05"}

    def rows(client):
        return client.get("/banner-previews", params=params).json()

    with TestClient(main.app) as client:
        initial = rows(client)
        assert len(initial) == 12
        assert all(item["starts_on"] is None for item in initial)
        assert next(item for item in initial if item["title"] == "安娜")["url"].startswith("https://www.reddit.com/")
        silver = [item for item in initial if item["game"] == "白银之城"]
        assert len(silver) == 4 and all(item["status"] == "official_preview" for item in silver)

        with Session(engine) as db, db.begin():
            for key, game in (("nte-cn", "异环"), ("wuwa-cn", "鸣潮"), ("gacha-core-cn", "聚合卡池")):
                db.add(Source(key=key, game=game, name=game, url="https://example.test", region="CN"))
            for index, (key, title, day, body) in enumerate([
                ("nte-cn", "「安娜」限定棋盘", 22, ""),
                ("wuwa-cn", "「露希尔」角色活动唤取", 9, ""),
                ("gacha-core-cn", "角色活动唤取 · 安娜", 22, "游戏：鸣潮"),
                ("wuwa-cn", "4.1版本 角色活动唤取 · 安娜", 22, ""),
            ], 1):
                url = f"https://example.test/{index}"
                db.add(Announcement(id=index, source_key=key, external_id=str(index), observed_at="2026-12-05"))
                db.flush()
                db.add(AnnouncementRevision(id=index, announcement_id=index, digest=str(index), title=title, body=body,
                                            url=url, observed_at="2026-12-05"))
                db.flush()
                db.add(Event(announcement_id=index, evidence_id=index, event_key=str(index), title=title,
                             kind="activity", starts_on=date(2026, 12, day), active=True))
        assert rows(client) == initial
        with Session(engine) as db, db.begin():
            notice = Announcement(source_key="wuwa-cn", external_id="undated", observed_at="2026-12-06")
            db.add(notice)
            db.flush()
            db.add(AnnouncementRevision(
                announcement_id=notice.id, digest="undated", title="4.0版本「安娜」角色活动唤取预告",
                body="", url="https://example.test/official/undated", observed_at="2026-12-06",
                content_kind="official_article",
            ))
        undated, = [item for item in rows(client) if item["game"] == "鸣潮" and item["phase"] == "上半"]
        assert (undated["status"], undated["url"], undated["estimate"], undated["starts_on"]) == (
            "official_preview", "https://example.test/official/undated", None, None,
        )

        with Session(engine) as db, db.begin():
            for index, key, title, month, day in (
                (6, "wuwa-cn", "4.0版本上半角色活动唤取一览 · 更新名单", 12, 23),
                (7, "nte-cn", "「落幕之时」限定棋盘 · 妮夏", 1, 8),
            ):
                db.add(Announcement(id=index, source_key=key, external_id=str(index), observed_at="2026-12-06",
                                    official_url=f"https://example.test/official/{index}"))
                db.flush()
                db.add(AnnouncementRevision(id=index, announcement_id=index, digest=str(index), title=title, body="",
                                            url="https://example.test/archive", observed_at="2026-12-06"))
                db.flush()
                db.add(Event(announcement_id=index, evidence_id=index, event_key=str(index), title=title,
                             kind="activity", starts_on=date(2026 if month == 12 else 2027, month, day),
                             starts_at="10:00", active=True))
        confirmed = [item for item in rows(client) if item["status"] == "confirmed"]
        assert {(item["game"], item["starts_on"], item["url"]) for item in confirmed} == {
            ("鸣潮", "2026-12-23", "https://example.test/official/6"),
            ("异环", "2027-01-08", "https://example.test/official/7"),
        }
        assert all(item["estimate"] is None for item in confirmed)
        assert client.get("/banner-previews", params={"as_of": "2027-02-01"}).json() == []
    engine.dispose()


def test_another_game_uses_same_catalog_and_preserves_other_pools_in_same_phase(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'genshin.db'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)
    with Session(engine) as db, db.begin():
        db.add(Source(key="genshin-cn", game="原神", name="原神官网", url="https://example.test", region="CN"))
        for index, title in (
            (1, "7.3版本上半角色活动祈愿一览"),
            (2, "7.3版本「安娜丝塔夏」角色活动祈愿"),
            (3, "7.3版本「达妮卡的弓」武器活动祈愿"),
            (4, "7.3版本「达妮卡娜」角色活动祈愿"),
        ):
            db.add(Announcement(id=index, source_key="genshin-cn", external_id=str(index), observed_at="2026-12-05",
                                official_url=f"https://example.test/wish/{index}"))
            db.flush()
            db.add(AnnouncementRevision(id=index, announcement_id=index, title=title, url=f"https://example.test/{index}",
                                        body="", digest=str(index), observed_at="2026-12-05"))
            db.flush()
            db.add(Event(announcement_id=index, evidence_id=index, event_key=str(index), title=title,
                         kind="activity", starts_on=date(2026, 12, 16), active=True))
    with TestClient(main.app) as client:
        response = client.get("/banner-previews", params={"as_of": "2026-12-05"})
        catalog = {row["id"]: row for row in response.json() if row["game"] == "原神"}
        first = catalog["genshin-73-anastasia"]
        assert (first["status"], first["url"], first["estimated_on"]) == (
            "confirmed", "https://example.test/wish/2", None,
        )
        second = catalog["genshin-73-danica"]
        assert (second["status"], second["estimated_on"]) == ("official_preview", "2026-12-16")
    engine.dispose()


def test_version_forecast_is_replaced_by_official_release_then_published_event(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'versions.db'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)
    url = "https://example.test/official"

    def add_revision(announcement_id, title, body, *, kind=None):
        with Session(engine) as db, db.begin():
            db.add(Announcement(id=announcement_id, source_key="nte-cn", external_id=str(announcement_id),
                                observed_at="2026-12-06", official_url=f"{url}/{announcement_id}"))
            db.flush()
            db.add(AnnouncementRevision(id=announcement_id, announcement_id=announcement_id, title=title,
                                        body=body, url=url, observed_at="2026-12-06", digest=str(announcement_id),
                                        content_kind="official_article"))
            db.flush()
            if kind:
                db.add(Event(announcement_id=announcement_id, evidence_id=announcement_id, event_key="1",
                             title=title, kind=kind, starts_on=date(2026, 12, 19), active=True))

    with Session(engine) as db, db.begin():
        db.add(Source(key="nte-cn", game="异环", name="异环官网", url=url, region="CN"))
    with TestClient(main.app) as client:
        params = {"as_of": "2026-12-05", "kind": "version"}

        def nte():
            return next(row for row in client.get("/schedule-previews", params=params).json() if row["game"] == "异环")

        forecast = nte()
        assert (forecast["status"], forecast["estimated_on"], forecast["announced_on"]) == (
            "forecast", "2026-12-17", None,
        )
        add_revision(1, "1.6版本前瞻特别节目", "1.6版本前瞻特别节目将于2026年12月15日19:30开启")
        add_revision(2, "1.6版本下半阶段开启", "", kind="version")
        assert nte() == forecast

        add_revision(3, "版本更新预告", "1.6版本「绯愿的终幕曲」将于12月19日正式更新。")
        official = nte()
        assert (official["status"], official["url"], official["announced_on"], official["estimated_on"]) == (
            "official_preview", f"{url}/3", "2026-12-19", None,
        )
        assert official["estimate"] is None

        add_revision(4, "1.6版本「绯愿的终幕曲」更新公告", "", kind="version")
        published = nte()
        assert (published["status"], published["starts_on"], published["url"]) == (
            "confirmed", "2026-12-19", f"{url}/4",
        )
        events = client.get("/events", params={"start": "2026-12-19", "kind": "version"}).json()
        assert any(event["id"] == published["event_id"] for event in events)
        assert all(row["kind"] == "banner" for row in client.get("/banner-previews", params=params).json())
    engine.dispose()


def test_silverpalace_official_collector_publishes_dated_banners_and_replaces_preview(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'silver.db'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)
    url = "https://www.sina.cn/news/detail/1.html"

    async def read(*args, **kwargs):
        return [
            CollectedAnnouncement(external_id="official-banners", title="1.0版本首期限时破幕公告", url=url,
                                  content_kind="official_article", body=(
                                      "2026-12-08 15:00\n"
                                      "限时剧目「蝼蚁的复仇」\n"
                                      "开放时间：2026年12月14日11:00~2027年1月4日09:59\n"
                                      "限时独白「她心、炉芯」\n"
                                      "开放时间：2026年12月14日11:00~2027年1月4日09:59"
                                  )),
            CollectedAnnouncement(external_id="official-launch", title="公测定档", url=url + "#launch",
                                  content_kind="official_article", body="2026-12-05\n《白银之城》将于2026年12月14日公测"),
        ]

    monkeypatch.setattr(silverpalace, "read_official_weibo", read)
    assert ingest(engine, None, **silverpalace.SILVERPALACE_SOURCE)["announcements"] == 2
    assert review_silverpalace_banners(engine, silverpalace.SILVERPALACE_SOURCE) == {
        "published": 2, "needs_review": 0,
    }
    with TestClient(main.app) as client:
        cards = [item for item in client.get("/banner-previews", params={"as_of": "2026-12-05"}).json()
                 if item["game"] == "白银之城"]
        assert [(item["status"], item["starts_on"]) for item in cards] == [
            ("confirmed", "2026-12-14"), ("confirmed", "2026-12-14"),
            ("official_preview", None), ("official_preview", None),
        ]
        assert {item["url"] for item in cards if item["status"] == "confirmed"} == {url}
        banners = client.get("/events", params={"start": "2026-12-14", "end": "2027-01-05", "kind": "banner"}).json()
        assert {item["id"] for item in banners} == {item["event_id"] for item in cards if item["event_id"]}
    engine.dispose()


def test_undated_banners_anchor_to_version_or_launch_date(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'anchors.db'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)

    with TestClient(main.app) as client:
        rows = {item["id"]: item for item in client.get("/banner-previews", params={"as_of": "2026-12-05"}).json()}
        # 白银之城 1.0 第一期与第二期均锚定至 1.0 公测日期 2026-12-14
        for preview_id in ("silver-cinderella", "silver-cinderella-motive", "silver-red-rose", "silver-red-rose-motive"):
            assert rows[preview_id]["estimated_on"] == "2026-12-14"
        assert "第二期日期待公布" in rows["silver-red-rose"]["estimate"]

        # 原神 7.3 下半无独立日期，默认锚定至 7.3 版本日期 2026-12-16
        for preview_id in ("genshin-73-nicole", "genshin-73-varka"):
            assert rows[preview_id]["estimated_on"] == "2026-12-16"
            assert "下半日期待公布" in rows[preview_id]["estimate"]

        # 异环 1.6 下半绘莉默认锚定至 1.6 版本预计日期 2026-12-17
        assert rows["nte-hotori"]["estimated_on"] == "2026-12-17"
        assert "下半日期待公布" in rows["nte-hotori"]["estimate"]

        # 若数据库中存在已确认的开服或版本更新事件，未定档的卡池自动跟随该日期
        with Session(engine) as db, db.begin():
            db.add(Source(key="taptap-cn-launches", game="聚合开服", name="TapTap", url="https://example.test", region="CN"))
            db.add(Announcement(id=1, source_key="taptap-cn-launches", external_id="launch-1", observed_at="2026-12-06"))
            db.flush()
            db.add(AnnouncementRevision(id=1, announcement_id=1, digest="l1", title="白银之城公测开服",
                                        body="游戏：白银之城", url="https://example.test/launch", observed_at="2026-12-06"))
            db.flush()
            db.add(Event(announcement_id=1, evidence_id=1, event_key="l1", title="白银之城公测开服",
                         kind="launch", starts_on=date(2026, 12, 15), active=True))

            db.add(Source(key="nte-cn", game="异环", name="异环官网", url="https://example.test", region="CN"))
            db.add(Announcement(id=2, source_key="nte-cn", external_id="ver-16", observed_at="2026-12-06"))
            db.flush()
            db.add(AnnouncementRevision(id=2, announcement_id=2, digest="v16", title="1.6版本「绯愿的终幕曲」更新公告",
                                        body="", url="https://example.test/v16", observed_at="2026-12-06"))
            db.flush()
            db.add(Event(announcement_id=2, evidence_id=2, event_key="v16", title="1.6版本「绯愿的终幕曲」更新公告",
                         kind="version", starts_on=date(2026, 12, 19), active=True))

        updated = {item["id"]: item for item in client.get("/banner-previews", params={"as_of": "2026-12-05"}).json()}
        assert updated["silver-red-rose"]["estimated_on"] == "2026-12-15"
        assert "开服日期" in updated["silver-red-rose"]["estimate"]
        assert updated["nte-hotori"]["estimated_on"] == "2026-12-19"
        assert "版本日期" in updated["nte-hotori"]["estimate"]
    engine.dispose()
