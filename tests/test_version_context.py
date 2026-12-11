from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from apps.api import main
from apps.api.db import Base
from apps.api.models import Announcement, AnnouncementRevision, Event, EventRevision, Source
from apps.api.version_context import VersionContext
from workers.cn_games_review import cn_official_candidates, wuwa_version_activities


def test_ongoing_arknights_story_is_visible_after_opening_but_not_after_ending(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)
    with Session(engine) as db, db.begin():
        db.add(Source(key="arknights-cn", game="明日方舟", name="官网", url="https://example.test", region="CN"))
        db.flush()
        announcement = Announcement(source_key="arknights-cn", external_id="story", observed_at="2026-12-01")
        db.add(announcement)
        db.flush()
        revision = AnnouncementRevision(announcement_id=announcement.id, digest="story", title="官方公告",
                                        url="https://example.test/story", body="原文", observed_at="2026-12-01")
        db.add(revision)
        db.flush()
        for key, title in (("story", "SideStory「星星不愿入睡」"), ("maintenance", "版本维护")):
            db.add(Event(announcement_id=announcement.id, evidence_id=revision.id, event_key=key,
                         title=title, kind="version", starts_on=date(2026, 12, 2),
                         ends_on=date(2026, 12, 23), active=True))
    with TestClient(main.app) as client:
        rows = client.get("/events", params={"start": "2026-12-11", "end": "2026-12-23", "kind": "version"}).json()
        assert [row["title"] for row in rows] == ["SideStory「星星不愿入睡」"]
        assert client.get("/events", params={"start": "2026-12-24", "end": "2026-12-25", "kind": "version"}).json() == []


def test_nte_official_phase_applies_to_role_and_arc_pools_without_version_event():
    context = VersionContext([], [])
    source = Source(key="nte-cn-bili", game="异环")
    revision = AnnouncementRevision(title="《异环》1.6版本前瞻特别节目回顾", body="")
    for phase, start, end, titles in [
        ("上半", date(2026, 12, 17), date(2027, 1, 7),
         ("流彩理论 限定棋盘", "生命线 限定棋盘", "终局特刊 弧盘研募", "启门特刊 弧盘研募")),
        ("下半", date(2027, 1, 7), date(2027, 1, 28),
         ("人偶的悖论 限定棋盘", "惑心请影 限定棋盘", "花礼特刊 弧盘研募", "摄心特刊 弧盘研募")),
    ]:
        for title in titles:
            event = Event(kind="activity", title=title, starts_on=start, ends_on=end, ends_at="05:59")
            assert context.for_banner_phase((event, source, revision, None), None) == phase
            event.ends_at = None
            assert context.for_banner_phase((event, source, revision, None), None) == phase
            assert context.for_banner_phase(
                (event, source, AnnouncementRevision(title="异环1.7版本前瞻回顾"), None), None,
            ) is None


def test_banner_phase_uses_timed_handoff_and_keeps_whole_version_pool_generic():
    source = Source(key="example-cn", game="示例游戏")

    def row(event_id, kind, title, start, end=None, start_clock=None, end_clock=None):
        event = Event(id=event_id, kind=kind, title=title, starts_on=date.fromisoformat(start),
                      ends_on=date.fromisoformat(end) if end else None, starts_at=start_clock, ends_at=end_clock)
        return event, source, AnnouncementRevision(title=title, body=""), Announcement(id=event_id)

    base = row(1, "version", "3.8版本更新", "2026-11-12")
    upper = row(2, "activity", "角色卡池甲", "2026-11-12", "2026-11-27", "10:00", "11:59")
    lower = row(3, "activity", "角色卡池乙", "2026-11-27", "2026-12-15", "12:00", "12:00")
    full = row(4, "activity", "版本卡池丙", "2026-11-12", "2026-12-15", "10:00", "12:00")
    context = VersionContext([base], [upper, lower, full])
    assert [context.for_banner_phase(item, base) for item in (upper, lower, full)] == ["上半", "下半", "同期"]

    later = row(5, "activity", "角色卡池丁", "2026-12-03", "2026-12-21")
    assert VersionContext([base], [later]).for_banner_phase(later, base) == "下半"

    rotation = row(6, "activity", "复刻轮换征集", "2026-11-25", "2026-12-09")
    selected = row(7, "activity", "自选限时征集", "2026-11-25", "2026-12-09")
    assert context.for_banner_phase(rotation, base) == "下半"
    assert context.for_banner_phase(selected, base) == "同期"


def test_mixed_version_announcement_and_explicit_phase_are_separate():
    title = "「示例」3.8版本内容说明"
    body = (
        "✦更新维护时间：\n2026年11月12日04:00 ~ 2026年11月12日11:00（UTC+8）\n"
        "【版本活动】：\n[限定词条]签到活动\n✦活动时间：2026年11月19日04:00 ~ 2026年12月3日03:59\n"
        "✦商城全新上架内容✦"
    )
    version, = cn_official_candidates(title, body)
    activity, = wuwa_version_activities(title, body)
    assert (version["kind"], version["start"]["day"]) == ("version", "2026-11-12")
    assert (activity["kind"], activity["start"]["day"]) == ("activity", "2026-11-19")
    phase, = cn_official_candidates("3.8版本下半阶段开启公告", "开启时间：\n2026年12月3日10:00")
    assert (phase["kind"], phase["start"]["day"], phase["start"]["clock"]) == ("version", "2026-12-03", "10:00")
    pool, = cn_official_candidates(
        "3.8版本下半限时活动唤取", "2026年12月3日10:00 ~ 2026年12月21日03:59",
    )
    assert pool["kind"] == "activity"


def test_version_projection_links_activities_and_keeps_duplicate_announcement_evidence(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)
    stamp = "2026-11-12T04:00:00+08:00"
    with Session(engine) as db, db.begin():
        db.add(Source(key="test", name="官网", game="示例游戏", url="https://example.test", region="CN"))
        db.flush()
        for event_id, kind, title, day, body, excerpt in (
            (1, "version", "3.8版本更新维护预告", 12, "", None),
            (2, "version", "3.8版本内容说明", 12, "", None),
            (3, "activity", "3.8版本活动：签到", 19, "", None),
            (4, "activity", "常驻内容", 12, "", None),
            (5, "version", "3.8版本下半阶段开启", 27, "", None),
            (6, "activity", "3.7版本活动：返场", 18, "", None),
            (7, "activity", "3.8版本第一期卡池", 13, "", None),
            (8, "activity", "3.8版本限定卡池", 27, "", None),
            (9, "activity", "3.8版本自选卡池", 19, "", None),
            (10, "activity", "常驻卡池", 12, "", None),
        ):
            url = f"https://example.test/{event_id}"
            db.add(Announcement(id=event_id, source_key="test", external_id=str(event_id), observed_at=stamp))
            db.flush()
            db.add(AnnouncementRevision(id=event_id, announcement_id=event_id, digest=str(event_id),
                                        title=title, url=url, body=body, observed_at=stamp))
            db.flush()
            db.add(Event(id=event_id, announcement_id=event_id, evidence_id=event_id, event_key="1",
                         kind=kind, title=title, starts_on=date(2026, 11, day), active=True,
                         evidence_excerpt=excerpt))
    with TestClient(main.app) as client:
        show_all = {"hide_other_activities": "false"}
        rows = client.get("/events", params={"start": "2026-11-11", "end": "2026-11-30", **show_all}).json()
        assert {row["id"] for row in rows} == {1, 3, 4, 5, 6, 7, 8, 9, 10}
        by_id = {row["id"]: row for row in rows}
        assert by_id[3]["version"]["id"] == 1
        assert by_id[4]["version"] is None and by_id[6]["version"] is None
        assert by_id[5]["version"]["id"] == 1 and by_id[5]["version_phase"] == "下半"
        assert {event_id: by_id[event_id]["banner_phase"] for event_id in (7, 8, 9, 10)} == {
            7: "上半", 8: "下半", 9: "同期", 10: None,
        }
        assert client.get("/events/8/detail").json()["schedule"]["banner_phase"] == "下半"
        relations = client.get("/events/1/relations", params=show_all).json()
        assert {item["id"] for item in relations["activities"]} == {3, 7, 8, 9}
        assert [item["id"] for item in relations["phases"]] == [5]
        assert [item["url"] for item in relations["sources"]] == ["https://example.test/2"]
        assert client.get("/events/3/relations", params=show_all).json()["version"]["id"] == 1


def test_game_identity_across_calendar_filters_relations_and_history(monkeypatch, tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'detail.db'}")
    with engine.connect() as connection:
        connection.exec_driver_sql("PRAGMA journal_mode=WAL")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)
    stamp = "2026-12-01T10:00:00+08:00"
    reverse = "重返未来：1999"
    nte = "异环"
    aggregate = "gacha-core-cn"
    with Session(engine) as db, db.begin():
        db.add_all([
            Source(key=key, name=name, game=game, url="https://example.test", region="CN")
            for key, name, game in (
                ("re1999-cn", "重返未来官网", reverse),
                ("re1999-cn-weibo", "重返未来官方微博", reverse),
                ("nte-cn", "异环官网", nte),
                (aggregate, "聚合引擎", "聚合卡池"),
                ("taptap-cn-launches", "TapTap", "新游开服"),
                ("launch-only-cn", "新游官网", "仅开服官网游戏"),
                ("uncollected-cn", "待采集官网", "待采集游戏"),
            )
        ])
        for event_id, source_key, kind, title, body, day, active in (
            (1, "re1999-cn", "version", "3.8版本更新", f"游戏：{nte}", 1, True),
            (2, "nte-cn", "version", "3.8版本更新", "", 1, True),
            (3, "re1999-cn-weibo", "version", "3.8版本维护", "", 1, True),
            (4, aggregate, "activity", "3.8版本轮换征集", f"游戏：{reverse}", 2, True),
            (5, aggregate, "activity", "3.8版本限定棋盘", f"游戏：{nte}", 2, True),
            (6, aggregate, "activity", "3.8版本限时探索", f"游戏：{nte}", 2, True),
            (7, aggregate, "activity", "3.8版本限时卡池", "游戏：仅聚合游戏", 2, True),
            (8, aggregate, "activity", "3.8版本限时卡池", "游戏：\n卡池名称：未知", 2, True),
            (9, aggregate, "version", "3.8版本更新", f"游戏：{nte}", 1, True),
            (10, aggregate, "version", "3.8版本下半开启", f"游戏：{reverse}", 3, True),
            (11, aggregate, "version", "3.8版本更新", f"游戏：{nte}\n游戏：{reverse}", 1, True),
            (12, aggregate, "version", "3.8版本更新", "", 1, True),
            (13, aggregate, "activity", "3.8版本限时卡池", "游戏：已撤下游戏", 2, False),
            (14, "taptap-cn-launches", "launch", "新游公测", "游戏：仅开服游戏", 2, True),
            (15, aggregate, "activity", "3.8版本限时卡池", "游戏：聚合卡池", 2, True),
            (16, aggregate, "activity", "限时卡池", f"游戏：{reverse}", 1, True),
            (17, "launch-only-cn", "launch", "《仅开服官网游戏》首发", "", 2, True),
        ):
            url = f"https://example.test/{event_id}"
            db.add(Announcement(id=event_id, source_key=source_key, external_id=str(event_id), observed_at=stamp))
            db.add(AnnouncementRevision(id=event_id, announcement_id=event_id, digest=str(event_id),
                                        title=title, url=url, body=body, observed_at=stamp))
            fields = dict(evidence_id=event_id, title=title, kind=kind, starts_on=date(2026, 12, day),
                          active=active, evidence_excerpt=f"证据 {event_id}")
            db.add(Event(id=event_id, announcement_id=event_id, event_key="1", **fields))
            db.add(EventRevision(event_id=event_id, **fields))
            if event_id == 17:
                db.add(AnnouncementRevision(id=100, announcement_id=event_id, digest="reobserved",
                                            title=title, url=url, body=body, observed_at="2026-12-01T10:15:00+08:00"))
                db.add(EventRevision(event_id=event_id, **{
                    **fields, "evidence_id": 100, "title": "仅开服官网游戏 · 首发",
                }))

    with TestClient(main.app) as client:
        params = {"start": "2026-12-01", "end": "2026-12-04"}
        rows = {row["id"]: row for row in client.get("/events", params=params).json()}
        assert set(rows) == {1, 2, 4, 5, 6, 7, 8, 10, 11, 12, 14, 15, 16, 17}
        assert client.get("/events", params={"start": "2026-01-01"}).json() == []
        assert client.get("/events", params={"start": "2026-01-01", "end": "2026-12-04"}).status_code == 422
        assert {row["id"] for row in client.get("/events", params={**params, "kind": "banner"}).json()} == {
            4, 5, 7, 8, 15, 16,
        }
        assert client.get("/games").json() == sorted([reverse, nte, "仅聚合游戏"])
        assert rows[1]["game"] == reverse
        assert rows[2]["game"] == nte
        assert rows[14]["game"] == "仅开服游戏"
        assert rows[17]["game"] == "仅开服官网游戏"
        assert len(client.get("/events/17/history").json()) == 1
        for event_id, game, version_id in ((4, reverse, 1), (5, nte, 2), (6, nte, 2), (10, reverse, 1)):
            row = rows[event_id]
            assert (row["game"], row["version"]["id"], row["source"]) == (game, version_id, "聚合引擎")
            relations = client.get(f"/events/{event_id}/relations", params={"hide_other_activities": False})
            assert relations.json()["version"] == rows[version_id]
        for event_id in (7, 8, 11, 12, 15, 16):
            assert rows[event_id]["version"] is None
            assert client.get(f"/events/{event_id}/relations").json()["version"] is None

        reverse_detail = client.get("/events/1/relations").json()
        assert reverse_detail["activities"] == [rows[4]]
        assert reverse_detail["phases"] == [rows[10]]
        assert [item["url"] for item in reverse_detail["sources"]] == ["https://example.test/3"]
        nte_detail = client.get("/events/2/relations").json()
        assert nte_detail["activities"] == [rows[5]]
        assert nte_detail["phases"] == []
        assert [(item["url"], item["excerpt"]) for item in nte_detail["sources"]] == [
            ("https://example.test/9", "证据 9"),
        ]
        assert client.get("/events/9/relations").json() == nte_detail
        assert client.get("/events/6/history").status_code == 404
        for event_id in (4, 5, 6):
            params = {"hide_other_activities": False} if event_id == 6 else {}
            change, = client.get(f"/events/{event_id}/history", params=params).json()
            assert change["kind"] == rows[event_id]["kind"]
            assert change["evidence"] == rows[event_id]["evidence"]
        endpoint = "/events/2/detail"
        detail = client.get(endpoint).json()
        assert detail["status"] == "available"
        assert detail["schedule"] == rows[2]
        assert {activity["id"] for activity in detail["relations"]["activities"]} == {5, 6}
        assert detail["relations"]["sources"] == nte_detail["sources"]
        with Session(engine) as db, db.begin():
            db.get(Event, 5).active = False
            event = db.get(Event, 2)
            event.starts_on = date(2026, 12, 5)
            revision = db.get(AnnouncementRevision, 2)
            revision.url = "https://example.test/updated"
            db.add(EventRevision(event_id=2, evidence_id=2, title=event.title, kind=event.kind,
                                 starts_on=event.starts_on, active=True))
        assert 2 not in {row["id"] for row in client.get(
            "/events", params={"start": "2026-12-01", "end": "2026-12-04"},
        ).json()}
        updated = client.get(endpoint).json()
        assert updated["status"] == "available"
        assert updated["schedule"]["starts_on"] == updated["changes"][0]["starts_on"] == "2026-12-05"
        assert updated["schedule"]["evidence"]["url"] == "https://example.test/updated"
        assert updated["relations"]["activities"] == []
        original_relations = main._event_relations

        def withdraw_before_reading_relations(*args, **kwargs):
            with Session(engine) as db, db.begin():
                db.get(Event, 2).active = False
                db.get(AnnouncementRevision, 2).url = "https://example.test/withdrawn"
            return original_relations(*args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(main, "_event_relations", withdraw_before_reading_relations)
            during = client.get(endpoint).json()
        assert during == updated
        assert client.get(endpoint).json() == {"status": "unavailable"}
        assert client.get("/events/2/history", params={"hide_other_activities": False}).status_code == 404
    engine.dispose()


def test_limited_duration_activity_falls_back_to_latest_numbered_version(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)
    stamp = "2026-11-05T10:00:00+08:00"
    with Session(engine) as db, db.begin():
        db.add(Source(key="genshin-cn", name="原神官网", game="原神", url="https://example.test", region="CN"))
        db.flush()
        for eid, kind, title, start_day, end_day in (
            (1, "version", "「坏灭肇始之时」7.2版本更新说明", date(2026, 11, 4), None),
            (2, "version", "11月10日不停服更新公告", date(2026, 11, 10), None),
            (3, "activity", "「华黍由仪」祈愿", date(2026, 11, 24), date(2026, 12, 15)),
            (4, "activity", "跨版本长期福利活动", date(2026, 11, 5), date(2027, 2, 1)),
        ):
            db.add(Announcement(id=eid, source_key="genshin-cn", external_id=str(eid), observed_at=stamp))
            db.flush()
            db.add(AnnouncementRevision(id=eid, announcement_id=eid, digest=str(eid),
                                        title=title, url=f"https://example.test/{eid}", body="", observed_at=stamp))
            db.flush()
            db.add(Event(id=eid, announcement_id=eid, evidence_id=eid, event_key="1",
                         kind=kind, title=title, starts_on=start_day, ends_on=end_day, active=True))

    with TestClient(main.app) as client:
        rows = {row["id"]: row for row in client.get(
            "/events", params={"start": "2026-11-04", "end": "2026-12-20", "hide_other_activities": "false"},
        ).json()}
        # 限时祈愿自动关联至 7.2 主版本，且跳过无版本号的不停服更新
        assert rows[3]["version"]["id"] == 1
        assert rows[3]["version"]["number"] == "7.2"
        # 超过 60 天的跨版本长期活动保持不绑定
        assert rows[4]["version"] is None
    engine.dispose()
