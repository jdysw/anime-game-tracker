from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from apps.api import main
from apps.api.db import Base
from apps.api.models import Announcement, AnnouncementRevision, Event, Source
from workers.cn_games_review import cn_official_candidates, wuwa_version_activities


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
        assert {row["id"] for row in rows} == {1, 3, 4, 5, 6}
        by_id = {row["id"]: row for row in rows}
        assert by_id[3]["version"]["id"] == 1
        assert by_id[4]["version"] is None and by_id[6]["version"] is None
        assert by_id[5]["version"]["id"] == 1 and by_id[5]["version_phase"] == "下半"
        relations = client.get("/events/1/relations", params=show_all).json()
        assert [item["id"] for item in relations["activities"]] == [3]
        assert [item["id"] for item in relations["phases"]] == [5]
        assert [item["url"] for item in relations["sources"]] == ["https://example.test/2"]
        assert client.get("/events/3/relations", params=show_all).json()["version"]["id"] == 1
