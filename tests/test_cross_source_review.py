from collections import Counter

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from apps.api import main
from apps.api.db import Base
from apps.api.models import Announcement, AnnouncementRevision, Event, EventProposalReview, Source
from workers.cn_games_review import run_cn_game_review
from workers.gacha_core_review import run_gacha_core_review
from workers.official_review import review_official_source


@pytest.mark.parametrize(("title", "published"), [
    ("「秋日重逢」祈愿 · 角色甲", 1),
    ("「另一卡池」祈愿 · 角色乙", 0),
    ("「秋日重逢」武器祈愿 · 武器乙", 0),
])
def test_bilibili_banner_requires_identity_besides_the_shared_window(title, published):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    body = "2026-12-10 10:00 ~ 2026-12-20 10:00"
    stamp = "2026-12-05"
    with Session(engine) as db, db.begin():
        for key, headline in (("genshin-cn", "「秋日重逢」祈愿 · 角色甲"), ("genshin-cn-bili", title)):
            db.add(Source(key=key, name=key, game="原神", url="https://example.test", region="CN"))
            announcement = Announcement(source_key=key, external_id="1", observed_at=stamp)
            db.add(announcement)
            db.flush()
            db.add(AnnouncementRevision(announcement_id=announcement.id, title=headline, body=body,
                                        digest=key, observed_at=stamp, url="https://example.test/" + key,
                                        content_kind="official_article"))

    def candidates(headline, text):
        return [{
            "kind": "activity", "title": headline, "title_quote": headline,
            "start": {"day": "2026-12-10", "clock": "10:00", "year_inferred": False, "quote": text},
            "end": {"day": "2026-12-20", "clock": "10:00", "year_inferred": False, "quote": text},
        }]

    assert review_official_source(engine, "genshin-cn", "test", "test", candidates)["published"] == 1
    result = review_official_source(engine, "genshin-cn-bili", "test", "test", candidates)
    assert result == {"published": published, "needs_review": 1 - published}
    with Session(engine) as db:
        assert len(list(db.scalars(select(Event)))) == 1
        if published:
            review = db.scalar(select(EventProposalReview).where(EventProposalReview.linked_event_revision_id.is_not(None)))
            assert review is not None
    engine.dispose()


def test_archived_official_weibo_replaces_an_aggregate_roster():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    stamp = "2027-12-08"
    title = "「鸿羽若有凌云志」轮换征集"
    official = (
        "2026-11-22 12:00\n▶▶轮换征集更新预告◀◀\n"
        f"{title}将于「奇异吸引子」轮换征集结束后开启\n"
        "▶▶征集开放时间◀◀\n11/24 5:00 - 12/8 4:59\n"
        "▶▶UP角色◀◀\n★★★★★★：程和光（星）\n★★★★★：金蜜儿（星）、和平乌鲁（岩）"
    )
    with Session(engine) as db, db.begin():
        for key, game, headline, body in (
            ("gacha-core-cn", "聚合卡池", f"{title} · 程和光 / 婴儿蓝 / 金蜜儿",
             "游戏：重返未来：1999\n卡池时间：2026-11-24 05:00 ~ 2026-12-08 04:59"),
            ("re1999-cn-weibo", "重返未来：1999", "▶▶轮换征集更新预告◀◀", official),
        ):
            db.add(Source(key=key, name=key, game=game, url="https://example.test", region="CN"))
            announcement = Announcement(source_key=key, external_id="1", observed_at=stamp)
            db.add(announcement)
            db.flush()
            db.add(AnnouncementRevision(announcement_id=announcement.id, title=headline, body=body,
                                        digest=key, observed_at=stamp, url="https://example.test/" + key,
                                        content_kind="official_article"))
    assert run_gacha_core_review(engine)["published"] == 1
    with Session(engine) as db:
        event_id = db.scalar(select(Event.id))
        revision_id = db.scalar(select(AnnouncementRevision.id).where(AnnouncementRevision.body == official))
    assert run_cn_game_review(engine, "re1999_weibo", revision_id=revision_id)["published"] == 1
    with Session(engine) as db:
        event, = db.scalars(select(Event)).all()
        assert event.id == event_id
        assert event.evidence_id == revision_id
        assert event.title == f"{title} · 程和光 / 金蜜儿 / 和平乌鲁"
    engine.dispose()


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


def test_re1999_weibo_banner_extracts_pool_name_and_up_roles():
    from workers.cn_games_review import re1999_weibo_candidates

    body = (
        "2026-11-26 10:00\n"
        "#重返未来1999[超话]# #重返未来4.1版本#\n"
        "▶▶活动征集公告◀◀\n"
        "【证据列队舞】活动征集现已开启，六星兽灵感角色【伊芙琳】受邀概率UP！\n"
        "▶▶征集开放时间◀◀\n"
        "11/26 5:00-12/10 4:59\n"
        "▶▶UP角色◀◀\n"
        "★★★★★★：伊芙琳（兽）\n"
        "★★★★★：帕米埃（兽）、玛丽莲（兽）\n"
    )
    items = re1999_weibo_candidates("▶▶活动征集公告◀◀", body)
    assert len(items) == 1
    assert items[0]["title"] == "「证据列队舞」活动征集 · 伊芙琳 / 帕米埃 / 玛丽莲"
    assert items[0]["start"]["day"] == "2026-11-26"
    assert items[0]["end"]["day"] == "2026-12-10"


def test_re1999_xiaomi_single_line_rotation_banner_normalizes_and_dedups(tmp_path):
    from sqlalchemy import select
    from apps.api.models import Event

    engine = create_engine(f"sqlite:///{tmp_path / 're1999_rot.db'}")
    Base.metadata.create_all(engine)
    weibo_body = (
        "2026-12-06 10:00\n"
        "▶▶轮换征集更新预告◀◀\n"
        "「碎裂品」轮换征集将于「鸿羽若有凌云志」轮换征集结束后开启，六星智灵感角色【阿莱夫】受邀概率UP！\n"
        "▶▶征集开放时间◀◀\n"
        "12/8 5:00 - 12/22 4:59\n"
        "▶▶UP角色◀◀\n"
        "★★★★★★：阿莱夫（智）\n"
        "★★★★★：阿夫西维（木）、X（智）\n"
    )
    xiaomi_body = (
        "发布日期：2026-12-06\n"
        "▶▶轮换征集更新预告◀◀「碎裂品」轮换征集将于「鸿羽若有凌云志」轮换征集结束后开启，"
        "六星智灵感角色【阿莱夫】受邀概率UP！▶▶征集开放时间◀◀12/8 5:00 - 12/22 4:59"
        "▶▶UP角色◀◀★★★★★★：阿莱夫（智）★★★★★：阿夫西维（木）、X（智）▶▶征集说明◀◀"
    )
    with Session(engine) as db, db.begin():
        db.add_all([
            Source(key="re1999-cn-weibo", name="重返未来：1999官方微博", game="重返未来：1999", url="https://weibo.com", region="CN"),
            Source(key="re1999-cn", name="重返未来：1999国服官网", game="重返未来：1999", url="https://re.bluepoch.com", region="CN"),
        ])
        for key, ext_id, title, body in [
            ("re1999-cn-weibo", "wb-1", "▶▶轮换征集更新预告◀◀", weibo_body),
            ("re1999-cn", "xm-1", "「碎裂品」轮换征集即将开启，【阿莱夫】受邀概率UP！", xiaomi_body),
        ]:
            ann = Announcement(source_key=key, external_id=ext_id, observed_at="2026-12-06")
            db.add(ann)
            db.flush()
            db.add(AnnouncementRevision(
                announcement_id=ann.id, title=title, body=body, digest=ext_id,
                observed_at="2026-12-06", url=f"https://example.test/{ext_id}", content_kind="official_article",
            ))

    assert run_cn_game_review(engine, "re1999_weibo") == {"published": 1, "needs_review": 0}
    assert run_cn_game_review(engine, "re1999") == {"published": 1, "needs_review": 0}
    with Session(engine) as db:
        events = db.scalars(select(Event)).all()
        assert len(events) == 1
        assert events[0].title == "「碎裂品」轮换征集 · 阿莱夫 / 阿夫西维 / X"
    engine.dispose()
