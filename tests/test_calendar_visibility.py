from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from apps.api import main
from apps.api.calendar_visibility import visible_on_calendar
from apps.api.db import Base
from apps.api.models import Announcement, AnnouncementRevision, Event, Source


def test_arknights_offers_stay_out_of_public_calendar_and_version_details(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)
    stamp = "2026-12-02T04:00:00+08:00"
    with Session(engine) as db, db.begin():
        db.add(Source(key="arknights-cn", name="官网", game="明日方舟", url="https://example.test", region="CN"))
        db.flush()
        body = "SideStory「星星不愿入睡」限时活动开启"
        db.add_all([
            Announcement(id=i, source_key="arknights-cn", external_id=str(i), observed_at=stamp)
            for i in (1, 2)
        ])
        db.flush()
        db.add(AnnouncementRevision(id=1, announcement_id=1, digest="1", title="版本更新停机维护公告",
                                    url="https://example.test/1", body=body, observed_at=stamp))
        db.add(AnnouncementRevision(id=2, announcement_id=2, digest="2", title=body,
                                    url="https://example.test/2", body=body, observed_at=stamp))
        db.flush()
        for i, title in enumerate((
            "版本更新停机维护公告", body, "【星光集市】", "【惊奇幻想夜】限时寻访开启",
            "【冰原信使】&【时代】系列，新装限时上架", "复刻时装限时上架",
            "新增【梦途休憩小屋】主题家具，限时获取", "礼包限时上架",
        ), 1):
            announcement = 1 if i == 1 else 2
            db.add(Event(id=i, announcement_id=announcement, evidence_id=announcement, event_key=str(i),
                         kind="version" if i == 1 else "activity", title=title,
                         starts_on=date(2026, 12, 2), active=True))
    with TestClient(main.app) as client:
        params = {"start": "2026-12-02", "end": "2026-12-03", "kind": "activity"}
        assert [item["id"] for item in client.get("/events", params=params).json()] == [2, 3, 4]
        assert [item["id"] for item in client.get("/events/1/relations").json()["activities"]] == [2, 3, 4]
        assert client.get("/events/8/relations").status_code == 404
        assert client.get("/events/8/history").status_code == 404
    with Session(engine) as db:
        assert db.get(Event, 8).active
    engine.dispose()


def test_visibility_is_limited_to_base_arknights_merchandise():
    assert visible_on_calendar("明日方舟", "activity", "SideStory「雪山降临1101」复刻即将开启")
    assert visible_on_calendar("明日方舟", "activity", "「家具店奇遇」限时活动开启")
    assert not visible_on_calendar("明日方舟", "activity", "[活动预告]复刻时装限时上架")
    assert visible_on_calendar("明日方舟：终末地", "activity", "礼包限时上架")
    assert visible_on_calendar("明日方舟", "version", "礼包上架资源更新维护公告")
