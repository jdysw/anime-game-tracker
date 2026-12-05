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
        assert len(initial) == 8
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
