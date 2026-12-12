from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from apps.api import main
from apps.api.calendar_visibility import visible_on_calendar
from apps.api.db import Base
from apps.api.models import Announcement, AnnouncementRevision, Event, Source


def test_focus_is_default_in_calendar_and_details_and_can_be_disabled(monkeypatch):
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
        banner_params = {"start": "2026-12-02", "end": "2026-12-03", "kind": "banner"}
        assert [item["id"] for item in client.get("/events", params=banner_params).json()] == [4]
        activity_params = {"start": "2026-12-02", "end": "2026-12-03", "kind": "activity"}
        assert [item["id"] for item in client.get("/events", params=activity_params).json()] == [2, 3, 5, 6, 7, 8]
        assert [item["id"] for item in client.get("/events/1/relations").json()["activities"]] == [4]
        show_all = {"hide_other_activities": "false"}
        assert [item["id"] for item in client.get("/events/1/relations", params=show_all).json()["activities"]] == list(range(2, 9))
        assert client.get("/events/8/relations").status_code == 404
        assert client.get("/events/8/history").status_code == 404
        assert client.get("/events/8/relations", params=show_all).status_code == 200
        assert client.get("/events/8/history", params=show_all).status_code == 200
    with Session(engine) as db:
        assert db.get(Event, 8).active
    engine.dispose()


def test_focus_recognizes_banner_terms_across_games():
    for game, title in (
        ("明日方舟：终末地", "特许寻访说明"), ("原神", "角色活动祈愿"),
        ("崩坏：星穹铁道", "4.7版本活动跃迁"), ("绝区零", "3.4版本限时频段"),
        ("鸣潮", "角色活动唤取"), ("重返未来：1999", "轮换征集现已开启"),
        ("异环", "「离线的算式」限定棋盘"), ("异环", "「追猎特刊」弧盘研募计划"),
    ):
        assert visible_on_calendar(game, "activity", title)
    assert not visible_on_calendar("重返未来：1999", "activity", "乐评征集活动")
    assert not visible_on_calendar("绝区零", "activity", "调频签到领福利")
    assert not visible_on_calendar("白银之城", "activity", "公测预抽卡活动")
    assert visible_on_calendar("明日方舟", "version", "礼包上架资源更新维护公告")
    assert visible_on_calendar("白银之城", "launch", "白银之城公测开服")
    assert not visible_on_calendar("最终幻想14", "activity", "光战激励计划第二期", hide_other_activities=False)
    assert visible_on_calendar("明日方舟", "activity", "复刻时装限时上架", hide_other_activities=False)


def test_r1999_sra_style_activity_filtering():
    for filtered in (
        "衣着风尚",
        "活动奖励衣着 | 以舞曲描摹",
        "吼吼点唱机：荒野二元论",
        "「烛光所及之处」网页活动",
        "「众声漫游夜」现场原声专辑和主题音乐活动",
        "狂想与解构",
        "焦点闪回",
        "星光礼赠",
        "蜡泪所栖",
    ):
        assert not visible_on_calendar("重返未来：1999", "activity", filtered, hide_other_activities=False)

    for kept in (
        "荒野或仙境",
        "「白岸的誓约」",
        "「荒野或仙境·上篇」签到活动",
        "「爱丝琳·浮游」角色剧情活动",
        "鬃毛邮报",
        "鬃毛邮报·时代遗留物",
        "双重谐振",
        "和平角斗场",
    ):
        assert visible_on_calendar("重返未来：1999", "activity", kept, hide_other_activities=False)
