import pytest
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
        assert (second["status"], second["announced_on"], second["estimate"]) == (
            "official_preview", "2026-12-16", None,
        )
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
        assert official["title"] == "1.6版本「绯愿的终幕曲」"
        assert official["estimate"] is None

        add_revision(4, "1.6版本更新公告", "", kind="version")
        published = nte()
        assert (published["status"], published["starts_on"], published["url"]) == (
            "confirmed", "2026-12-19", f"{url}/4",
        )
        events = client.get("/events", params={"start": "2026-12-19", "kind": "version"}).json()
        formal = next(event for event in events if event["id"] == published["event_id"])
        assert formal["title"] == published["title"] == "1.6版本「绯愿的终幕曲」"
        add_revision(5, "1.6版本「官方更名」更新公告", "")
        assert nte()["title"] == "1.6版本「官方更名」"
        corrected = client.get(f"/events/{published['event_id']}/detail").json()
        assert corrected["schedule"]["title"] == "1.6版本「官方更名」"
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
        # 白银之城 1.0 第一期已官方定档 2026-12-14，第二期预计 2027-01-04
        assert rows["silver-cinderella"]["announced_on"] == "2026-12-14"
        assert rows["silver-red-rose"]["estimated_on"] == "2027-01-04"

        # 原神 7.3 下半无独立日期，默认锚定至 7.3 版本日期 2026-12-16
        for preview_id in ("genshin-73-nicole", "genshin-73-varka"):
            assert rows[preview_id]["estimated_on"] == "2026-12-16"
            assert "下半日期待公布" in rows[preview_id]["estimate"]

        # 异环 1.6 下半绘莉默认锚定至 1.6 版本预计日期 2026-12-17
        assert rows["nte-hotori"]["estimated_on"] == "2026-12-17"
        assert "下半日期待公布" in rows["nte-hotori"]["estimate"]

        # 若数据库中存在已确认的版本更新事件，未定档的下半卡池自动跟随该日期
        with Session(engine) as db, db.begin():
            db.add(Source(key="nte-cn", game="异环", name="异环官网", url="https://example.test", region="CN"))
            db.add(Announcement(id=2, source_key="nte-cn", external_id="ver-16", observed_at="2026-12-06"))
            db.flush()
            db.add(AnnouncementRevision(id=2, announcement_id=2, digest="v16", title="1.6版本「绯愿的终幕曲」更新公告",
                                        body="", url="https://example.test/v16", observed_at="2026-12-06"))
            db.flush()
            db.add(Event(announcement_id=2, evidence_id=2, event_key="v16", title="1.6版本「绯愿的终幕曲」更新公告",
                         kind="version", starts_on=date(2026, 12, 19), active=True))

        updated = {item["id"]: item for item in client.get("/banner-previews", params={"as_of": "2026-12-05"}).json()}
        assert updated["nte-hotori"]["estimated_on"] == "2026-12-19"
        assert "版本日期" in updated["nte-hotori"]["estimate"]
    engine.dispose()


def test_admin_manual_preview_and_coverage_gap_detection(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'manual.db'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setenv("TRACKER_ADMIN_TOKEN", "y" * 32)
    monkeypatch.setenv("TRACKER_ADMIN_USER", "tester")
    headers = {"Authorization": "Bearer " + "y" * 32}

    with Session(engine) as db, db.begin():
        db.add(Source(key="bilibili-cn-livestreams", game="前瞻直播", name="B站", url="https://example.test", region="CN"))
        db.add(Announcement(id=1, source_key="bilibili-cn-livestreams", external_id="ls1", observed_at="2026-12-05"))
        db.flush()
        db.add(AnnouncementRevision(id=1, announcement_id=1, digest="ls1", title="蓝色星原前瞻直播",
                                    body="游戏：蓝色星原：旅谣", url="https://example.test/ls1", observed_at="2026-12-05"))
        db.flush()
        db.add(Event(announcement_id=1, evidence_id=1, event_key="ls1", title="蓝色星原前瞻直播",
                     kind="livestream", starts_on=date.today(), active=True))

    with TestClient(main.app) as client:
        # Recent livestream with no version event/preview triggers a coverage gap
        coll = client.get("/admin/collection", headers=headers).json()
        assert any(g["game"] == "蓝色星原：旅谣" for g in coll["coverage_gaps"])

        # Operator adds manual version preview -> gap disappears and preview is live
        day = (date.today() + __import__("datetime").timedelta(days=10)).isoformat()
        created = client.post("/admin/previews", headers=headers, json={
            "game": "蓝色星原：旅谣",
            "version": "1.1",
            "kind": "version",
            "title": "1.1 版本「星海启程」",
            "day": day,
            "official": True,
            "source": "官方前瞻预告",
            "url": "https://example.test/promilia-11",
        }).json()
        assert created["status"] == "created"
        coll_after = client.get("/admin/collection", headers=headers).json()
        assert not any(g["game"] == "蓝色星原：旅谣" for g in coll_after["coverage_gaps"])
        previews = client.get("/schedule-previews", params={"as_of": date.today().isoformat(), "kind": "version"}).json()
        assert any(p["id"] == f"manual-{created['id']}" and p["announced_on"] == day for p in previews)

        # Deleting manual preview removes it cleanly
        deleted = client.delete(f"/admin/previews/{created['id']}", headers=headers)
        assert deleted.status_code == 200
    engine.dispose()


@pytest.mark.parametrize(("title", "body", "expected"), [
    ("《原神》7.3版本「她所眷爱的世界」前瞻特别节目回顾长图",
     "7.3版本「她所眷爱的世界」将于12月16日正式上线。", "7.3版本「她所眷爱的世界」"),
    ("7.3版本更新预告", "7.3版本将于12月16日正式上线。", "7.3版本「她所眷爱的世界」"),
    ("7.3版本更新预告", "7.3版本「官方新名称」将于12月16日正式上线。", "7.3版本「官方新名称」"),
])
def test_schedule_previews_normalizes_official_announcement_title(tmp_path, monkeypatch, title, body, expected):
    engine = create_engine(f"sqlite:///{tmp_path / 'genshin_ver.db'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)
    url = "https://www.bilibili.com/opus/123456"

    with Session(engine) as db, db.begin():
        db.add(Source(key="genshin-cn-bili", game="原神", name="B站官方动态 · 原神", url=url, region="CN"))
        db.add(Announcement(id=1, source_key="genshin-cn-bili", external_id="opus-1",
                            observed_at="2026-12-06", official_url=url))
        db.flush()
        db.add(AnnouncementRevision(
            id=1, announcement_id=1, digest="opus-1",
            title=title, body=body,
            url=url, observed_at="2026-12-06", content_kind="official_article",
        ))

    with TestClient(main.app) as client:
        rows = client.get("/schedule-previews", params={"as_of": "2026-12-06", "kind": "version"}).json()
        genshin = next(row for row in rows if row["game"] == "原神" and row["version"] == "7.3")
        assert genshin["status"] == "official_preview"
        assert genshin["title"] == expected
        assert genshin["announced_on"] == "2026-12-16"
    engine.dispose()


def test_admin_manual_banner_pool_validation(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'manual_validation.db'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setenv("TRACKER_ADMIN_TOKEN", "y" * 32)
    monkeypatch.setenv("TRACKER_ADMIN_USER", "tester")
    headers = {"Authorization": "Bearer " + "y" * 32}

    base_banner = {
        "game": "原神",
        "version": "8.1",
        "kind": "banner",
        "phase": "上半",
        "title": "神铸赋形 · 寒星之棘",
        "day": "2026-12-20",
        "official": True,
        "source": "官方前瞻预告",
        "url": "https://example.test/genshin-w1",
    }

    with TestClient(main.app) as client:
        assert client.post("/admin/previews", headers=headers, json=base_banner).status_code == 422
        assert client.post("/admin/previews", headers=headers, json={**base_banner, "pool": ""}).status_code == 422
        assert client.post("/admin/previews", headers=headers, json={**base_banner, "pool": "unknown"}).status_code == 422
        assert client.post("/admin/previews", headers=headers, json={
            **base_banner, "kind": "version", "pool": "weapon", "title": "8.1 版本「新章」",
        }).status_code == 422
        assert client.post("/admin/previews", headers=headers, json={
            **base_banner, "pool": "weapon", "version": "   ",
        }).status_code == 422
        assert client.post("/admin/previews", headers=headers, json={
            **base_banner, "pool": "weapon", "source": "   ",
        }).status_code == 422

        role_resp = client.post("/admin/previews", headers=headers, json={
            **base_banner,
            "version": "8.1版本",
            "pool": "role",
            "title": "星尘剑客 · 破晓之刃",
            "url": "https://example.test/genshin-role",
        })
        assert role_resp.status_code == 200
        assert role_resp.json()["kind"] == "banner"
        assert role_resp.json()["pool"] == "role"

        weapon_resp = client.post("/admin/previews", headers=headers, json={
            **base_banner,
            "version": "v8.1",
            "pool": "weapon",
        })
        assert weapon_resp.status_code == 200
        assert weapon_resp.json()["kind"] == "banner"
        assert weapon_resp.json()["pool"] == "weapon"

        forecasts = client.get("/admin/forecasts", headers=headers).json()
        by_id = {item["id"]: item for item in forecasts["manual_previews"]}
        role_item = by_id[role_resp.json()["id"]]
        weapon_item = by_id[weapon_resp.json()["id"]]
        assert role_item["version"] == "8.1" and role_item["pool"] == "role"
        assert "星尘剑客" in role_item["aliases"] and "破晓之刃" in role_item["aliases"]
        assert weapon_item["version"] == "8.1" and weapon_item["pool"] == "weapon"
        assert "寒星之棘" in weapon_item["aliases"]
        assert "神铸赋形" not in weapon_item["aliases"]
    engine.dispose()


def test_manual_weapon_and_role_banner_previews_replace_independently_by_pool(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'manual_pool_replace.db'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setenv("TRACKER_ADMIN_TOKEN", "y" * 32)
    monkeypatch.setenv("TRACKER_ADMIN_USER", "tester")
    headers = {"Authorization": "Bearer " + "y" * 32}

    with Session(engine) as db, db.begin():
        db.add(Source(key="genshin-cn", game="原神", name="原神官网", url="https://example.test", region="CN"))
        db.add(Source(key="zzz-cn", game="绝区零", name="绝区零官网", url="https://example.test", region="CN"))

    with TestClient(main.app) as client:
        role_id = client.post("/admin/previews", headers=headers, json={
            "game": "原神",
            "version": "8.1版本",
            "kind": "banner",
            "phase": "上半",
            "pool": "role",
            "title": "星尘剑客 · 破晓之刃",
            "day": "2026-12-20",
            "official": True,
            "source": "官方前瞻",
            "url": "https://example.test/manual-role",
        }).json()["id"]
        w1_id = client.post("/admin/previews", headers=headers, json={
            "game": "原神",
            "version": "8.1",
            "kind": "banner",
            "phase": "上半",
            "pool": "weapon",
            "title": "神铸赋形 · 寒星之棘",
            "day": "2026-12-20",
            "official": True,
            "source": "官方前瞻",
            "url": "https://example.test/manual-w1",
        }).json()["id"]
        w2_id = client.post("/admin/previews", headers=headers, json={
            "game": "原神",
            "version": "8.1",
            "kind": "banner",
            "phase": "上半",
            "pool": "weapon",
            "title": "神铸赋形 · 护摩之杖",
            "day": "2026-12-20",
            "official": True,
            "source": "官方前瞻",
            "url": "https://example.test/manual-w2",
        }).json()["id"]
        zzz_role_id = client.post("/admin/previews", headers=headers, json={
            "game": "绝区零",
            "version": "3.5",
            "kind": "banner",
            "phase": "上半",
            "pool": "role",
            "title": "「星夜序曲」独家频段 · 星见雅",
            "day": "2026-12-22",
            "official": True,
            "source": "官方前瞻",
            "url": "https://example.test/zzz-role",
        }).json()["id"]
        zzz_weapon_id = client.post("/admin/previews", headers=headers, json={
            "game": "绝区零",
            "version": "3.5",
            "kind": "banner",
            "phase": "上半",
            "pool": "weapon",
            "title": "「喧哗奏鸣」音擎频段 · 终末之弦",
            "day": "2026-12-22",
            "official": True,
            "source": "官方前瞻",
            "url": "https://example.test/zzz-weapon",
        }).json()["id"]

        initial = {item["id"]: item for item in client.get("/banner-previews", params={"as_of": "2026-12-06"}).json()}
        assert initial[f"manual-{role_id}"]["pool"] == "role"
        assert initial[f"manual-{w1_id}"]["pool"] == "weapon"
        assert initial[f"manual-{w2_id}"]["pool"] == "weapon"
        assert initial[f"manual-{zzz_weapon_id}"]["pool"] == "weapon"

        # 1) Undated official weapon announcement only replaces the matching weapon banner preview
        with Session(engine) as db, db.begin():
            db.add(Announcement(
                id=10, source_key="genshin-cn", external_id="w1-notice",
                observed_at="2026-12-06", official_url="https://example.test/official/genshin-w1",
            ))
            db.flush()
            db.add(AnnouncementRevision(
                id=10, announcement_id=10, digest="w1-notice",
                title="8.1版本「神铸赋形」武器活动祈愿：寒星之棘",
                body="2026-12-06\n8.1版本武器活动祈愿即将开启",
                url="https://example.test/archive/10", observed_at="2026-12-06",
                content_kind="official_article",
            ))

        after_notice = {item["id"]: item for item in client.get("/banner-previews", params={"as_of": "2026-12-06"}).json()}
        assert after_notice[f"manual-{w1_id}"]["url"] == "https://example.test/official/genshin-w1"
        assert after_notice[f"manual-{w2_id}"]["url"] == "https://example.test/manual-w2"
        assert after_notice[f"manual-{role_id}"]["url"] == "https://example.test/manual-role"

        # 2) Dated official role event confirms only the role preview, not weapon previews
        with Session(engine) as db, db.begin():
            db.add(Announcement(
                id=11, source_key="genshin-cn", external_id="role-ev",
                observed_at="2026-12-06", official_url="https://example.test/official/genshin-role",
            ))
            db.flush()
            db.add(AnnouncementRevision(
                id=11, announcement_id=11, digest="role-ev",
                title="8.1版本「破晓之刃」角色活动祈愿",
                body="", url="https://example.test/archive/11", observed_at="2026-12-06",
            ))
            db.flush()
            db.add(Event(
                id=11, announcement_id=11, evidence_id=11, event_key="role-ev",
                title="8.1版本「破晓之刃」角色活动祈愿", kind="activity",
                starts_on=date(2026, 12, 20), active=True,
            ))

        after_role = {item["id"]: item for item in client.get("/banner-previews", params={"as_of": "2026-12-06"}).json()}
        assert after_role[f"manual-{role_id}"]["status"] == "confirmed"
        assert after_role[f"manual-{role_id}"]["event_id"] == 11
        assert after_role[f"manual-{w1_id}"]["status"] == "official_preview"
        assert after_role[f"manual-{w2_id}"]["status"] == "official_preview"

        # 3) Dated official weapon event replaces only the matching weapon preview (no false match via 神铸赋形)
        with Session(engine) as db, db.begin():
            db.add(Announcement(
                id=12, source_key="genshin-cn", external_id="w1-ev",
                observed_at="2026-12-06", official_url="https://example.test/official/genshin-w1-confirmed",
            ))
            db.flush()
            db.add(AnnouncementRevision(
                id=12, announcement_id=12, digest="w1-ev",
                title="8.1版本「神铸赋形」武器活动祈愿 · 寒星之棘",
                body="", url="https://example.test/archive/12", observed_at="2026-12-06",
            ))
            db.flush()
            db.add(Event(
                id=12, announcement_id=12, evidence_id=12, event_key="w1-ev",
                title="8.1版本「神铸赋形」武器活动祈愿 · 寒星之棘", kind="activity",
                starts_on=date(2026, 12, 20), active=True,
            ))

            # 4) Standalone ZZZ W-Engine banner replaces ZZZ weapon preview, not ZZZ role preview
            db.add(Announcement(
                id=13, source_key="zzz-cn", external_id="zzz-w-ev",
                observed_at="2026-12-06", official_url="https://example.test/official/zzz-weapon",
            ))
            db.flush()
            db.add(AnnouncementRevision(
                id=13, announcement_id=13, digest="zzz-w-ev",
                title="3.5版本「喧哗奏鸣」音擎频段 · 终末之弦",
                body="", url="https://example.test/archive/13", observed_at="2026-12-06",
            ))
            db.flush()
            db.add(Event(
                id=13, announcement_id=13, evidence_id=13, event_key="zzz-w-ev",
                title="3.5版本「喧哗奏鸣」音擎频段 · 终末之弦", kind="activity",
                starts_on=date(2026, 12, 22), active=True,
            ))

        final = {item["id"]: item for item in client.get("/banner-previews", params={"as_of": "2026-12-06"}).json()}
        assert (final[f"manual-{w1_id}"]["status"], final[f"manual-{w1_id}"]["event_id"], final[f"manual-{w1_id}"]["url"]) == (
            "confirmed", 12, "https://example.test/official/genshin-w1-confirmed",
        )
        assert final[f"manual-{w2_id}"]["status"] == "official_preview"
        assert final[f"manual-{w2_id}"]["event_id"] is None
        assert (final[f"manual-{zzz_weapon_id}"]["status"], final[f"manual-{zzz_weapon_id}"]["event_id"]) == (
            "confirmed", 13,
        )
        assert final[f"manual-{zzz_role_id}"]["status"] == "official_preview"
        assert final[f"manual-{zzz_role_id}"]["event_id"] is None
    engine.dispose()


def test_banner_title_preserves_details_until_official_lineup_replaces_them():
    from dataclasses import replace

    from apps.api.banner_previews import PREVIEWS, _preview_title

    preview = replace(next(item for item in PREVIEWS if item.game == "原神" and item.kind == "banner"),
                      title="「旧池」祈愿 · 角色甲 / 角色乙")
    assert _preview_title(preview, preview.title, "7.3版本卡池预告") == preview.title
    assert _preview_title(preview, preview.title, "「旧池」祈愿即将开启") == preview.title
    assert _preview_title(preview, preview.title, "「新池」祈愿") == "「新池」祈愿 · 角色甲 / 角色乙"
    assert _preview_title(preview, preview.title, "「旧池」祈愿：「角色甲」概率UP！") == preview.title
    assert _preview_title(preview, preview.title, "「旧池」祈愿：角色乙取消UP") == "「旧池」祈愿 · 角色甲"
    assert _preview_title(
        preview, preview.title, "「新池」祈愿：「角色丙」概率UP！", complete_lineup=True,
    ) == "「新池」祈愿 · 角色丙"


def test_announced_version_date_promotes_official_phase1_previews(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'propagate.db'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)

    with TestClient(main.app) as client:
        items = {item["id"]: item for item in client.get("/schedule-previews", params={"as_of": "2026-12-10"}).json()}
        for pid in ("genshin-73-anastasia", "genshin-73-danica"):
            assert items[pid]["status"] == "official_preview"
            assert items[pid]["announced_on"] == "2026-12-16"
            assert items[pid]["estimated_on"] is None
            assert items[pid]["estimate"] is None

        for pid in ("genshin-73-nicole", "genshin-73-varka"):
            assert items[pid]["announced_on"] is None
            assert items[pid]["estimated_on"] == "2026-12-16"
            assert items[pid]["estimate"] == "下半日期待公布 · 暂按 7.3 版本日期"

        assert items["wuwa-anna"]["status"] == "forecast"
        assert items["wuwa-anna"]["announced_on"] is None
        assert items["wuwa-anna"]["estimated_on"] == "2026-12-22"
    engine.dispose()


def test_recap_with_ocr_upgrades_forecast_version_and_banners_and_guards_titles(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'recap_ocr.db'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)

    with Session(engine) as db, db.begin():
        db.add(Source(key="nte-cn-bili", game="异环", name="B站官方动态 · 异环", url="https://space.bilibili.com/1", region="CN"))
        db.add(Source(key="genshin-cn-bili", game="原神", name="B站官方动态 · 原神", url="https://space.bilibili.com/2", region="CN"))
        db.add(Announcement(id=1, source_key="nte-cn-bili", external_id="recap-16", observed_at="2026-12-10"))
        db.add(Announcement(id=2, source_key="genshin-cn-bili", external_id="wish-73", observed_at="2026-12-10"))
        db.flush()
        db.add(AnnouncementRevision(
            id=1, announcement_id=1, digest="recap-16",
            title="《异环》1.6版本前瞻特别节目回顾",
            body="《异环》1.6版本「绯愿的终幕曲」将于12月17日版本更新后开启！",
            ocr_text=(
                "限定棋盘\n流彩理论\n妮夏\n12月17日版本更新后-1月7日05:59\n"
                "限定棋盘\n绘莉\n惑心请影\n残虹\n1月7日更新维护后-1月28日05:59"
            ),
            url="https://t.bilibili.com/1279812467280576535",
            observed_at="2026-12-10",
            content_kind="official_media",
        ))
        db.add(AnnouncementRevision(
            id=2, announcement_id=2, digest="wish-73",
            title="《原神》7.3版本「神铸赋形」武器祈愿",
            body="「神铸赋形」武器祈愿即将开启",
            url="https://t.bilibili.com/999",
            observed_at="2026-12-10",
            content_kind="official_article",
        ))

    with TestClient(main.app) as client:
        items = {item["id"]: item for item in client.get("/schedule-previews", params={"as_of": "2026-12-10"}).json()}
        assert (items["version-nte-16"]["status"], items["version-nte-16"]["announced_on"], items["version-nte-16"]["estimate"]) == (
            "official_preview", "2026-12-17", None,
        )
        assert items["version-nte-16"]["source"] == "B站官方动态 · 异环"

        assert (
            items["nte-nitsa"]["status"],
            items["nte-nitsa"]["announced_on"],
            items["nte-nitsa"]["ends_on"],
            items["nte-nitsa"]["ends_at"],
            items["nte-nitsa"]["estimate"],
            items["nte-nitsa"]["title"],
        ) == ("official_preview", "2026-12-17", "2027-01-07", "05:59", None, "妮夏")
        assert (
            items["nte-hotori"]["status"],
            items["nte-hotori"]["announced_on"],
            items["nte-hotori"]["ends_on"],
            items["nte-hotori"]["ends_at"],
            items["nte-hotori"]["estimated_on"],
            items["nte-hotori"]["estimate"],
            items["nte-hotori"]["title"],
        ) == ("official_preview", "2027-01-07", "2027-01-28", "05:59", None, None, "绘莉")
        assert items["version-genshin-73"]["title"] == "7.3版本「她所眷爱的世界」"
    engine.dispose()
