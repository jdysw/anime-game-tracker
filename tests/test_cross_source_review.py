from collections import Counter

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from apps.api import main
from apps.api.db import Base
from apps.api.models import Announcement, AnnouncementRevision, Source
from workers.cn_games_review import run_cn_game_review
from workers.gacha_core_review import run_gacha_core_review


@pytest.mark.parametrize("order", [
    ("aggregate", "preview", "site", "weibo", "adjustment"),
    ("adjustment", "weibo", "site", "preview", "aggregate"),
    ("weibo", "preview", "aggregate", "site", "adjustment"),
])
@pytest.mark.parametrize("banner", [False, True])
def test_cross_source_review_keeps_one_event_and_all_evidence(tmp_path, monkeypatch, order, banner):
    engine = create_engine(f"sqlite:///{tmp_path / 'calendar.db'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)
    game = "重返未来：1999"
    old_window = "2026-12-10 10:00 ~ 2027-01-21 04:59"
    preview_body = f"游戏：{game}\n活动时间：{old_window}"
    original_range = "2026年12月10日10:00~2027年1月21日04:59"
    new_range = "2026年12月18日12:00~2027年1月20日04:59"
    records = {
        "aggregate": ("gacha-core-cn", "白岸的誓约", preview_body),
        "preview": ("gacha-core-cn", "白岸的誓约", preview_body
                    + "\n官方游戏内公告 #4181：版本活动一览\n公告开始原文：12/10 10:00"
                      "\n公告结束原文：1/21 04:59"),
        "site": ("re1999-cn", "「白岸的誓约」活动即将开启！", original_range),
        "weibo": ("re1999-cn-weibo", "「白岸的誓约」活动即将开启！",
                  f"▶▶活动时间◀◀\n{original_range}"),
        "adjustment": ("re1999-cn", "「白岸的誓约」活动时间调整公告",
                       f"原定：{original_range}\n活动时间调整为：{new_range}"),
        "other_game": ("gacha-core-cn", "白岸的誓约", f"游戏：异环\n活动时间：{old_window}"),
        "another_edition": ("re1999-cn", "「白岸的誓约」活动即将开启！",
                            "2027年1月22日10:00~2027年2月10日04:59"),
    }
    if banner:
        records = {
            name: (key, title.replace("白岸的誓约", "湖的礼遇").replace("活动", "限时征集"),
                   body.replace("活动时间", "征集时间") if key != "gacha-core-cn"
                   else body.replace("活动时间", "卡池时间"))
            for name, (key, title, body) in records.items()
        }
        for name in ("aggregate", "preview", "other_game"):
            key, _, body = records[name]
            records[name] = (key, "「湖的礼遇」限时征集 · 角色甲", body)
    with Session(engine) as db, db.begin():
        db.add_all([
            Source(key=key, name=label, game=name, url="https://example.test", region="CN")
            for key, label, name in (
                ("gacha-core-cn", "聚合来源", "聚合卡池"),
                ("re1999-cn", "官网", game),
                ("re1999-cn-weibo", "微博", game),
            )
        ])
    for name in ("other_game", *order, "another_edition"):
        key, title, body = records[name]
        with Session(engine) as db, db.begin():
            announcement = Announcement(source_key=key, external_id=name, observed_at="2026-12-05")
            db.add(announcement)
            db.flush()
            db.add(AnnouncementRevision(announcement_id=announcement.id, title=title, body=body,
                                        digest=name, observed_at="2026-12-05", url=f"https://example.test/{name}",
                                        content_kind="official_article"))
        if key == "gacha-core-cn":
            assert run_gacha_core_review(engine) == {"published": 1, "needs_review": 0}, name
        else:
            collector = "re1999_weibo" if key == "re1999-cn-weibo" else "re1999"
            assert run_cn_game_review(engine, collector) == {"published": 1, "needs_review": 0}, name

    with TestClient(main.app) as client:
        params = {"start": "2026-12-10", "end": "2027-02-12", "hide_other_activities": False}
        events = client.get("/events", params=params).json()
        assert Counter(row["game"] for row in events) == {game: 2, "异环": 1}
        current, = [row for row in events if row["starts_on"] == "2026-12-18" and row["game"] == game]
        assert current["kind"] == ("banner" if banner else "activity")
        assert current["evidence"]["url"] == "https://example.test/adjustment"
        assert current["starts_at"] == "12:00"
        assert next(row for row in events if row["game"] == "异环")["starts_at"] == "10:00"
        assert any(row["starts_on"] == "2027-01-22" for row in events)
        history = client.get(f"/events/{current['id']}/history", params=params).json()
        all_evidence = [row["evidence"] for row in history] + [
            source for row in history for source in row["related_sources"]
        ]
        assert {row["url"].rsplit("/", 1)[-1] for row in all_evidence} == set(order)
        assert all(row["excerpt"] for row in all_evidence)
    engine.dispose()
