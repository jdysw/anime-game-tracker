from datetime import date

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from apps.api.db import Base
from apps.api.models import Announcement, AnnouncementRevision, Event, EventProposalBatch, EventProposalReview, Source
from workers.bilibili_dynamics_review import run_bilibili_dynamics_review

NTE_RECAP_IMAGE_BANNERS = """\
异环
排愿的终幕曲
+1.6版本前瞻回顾
全新角色
绘莉
限定棋盘
所有「限定棋盘」共享S级角色保底计数、集点赠礼计数和棋盘变格计数；
装扮礼遇活动计数仅跟随对应棋盘，不同棋盘互相独立，
同名棋盘的对应礼遇活动计数将被保留。
流彩理论
+限定棋盘+
妮夏
12月17日版本更新后-1月7日05:59
NTE
生命线
限定棋盘
伊洛伊
12月17日级本更新后-1
1月7日0
NTE
人偶的悖论
Ellie?
限定棋盘
绘莉
NTE
惑心请影
限定棋盘、
残虹
1月7日更新维护后-1月28日05:59
NTE
弧盘研募计划
"""


def test_nte_recap_ocr_publishes_all_new_and_rerun_banners(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'nte_ocr.db'}")
    Base.metadata.create_all(engine)

    with Session(engine) as db, db.begin():
        db.add(Source(
            key="nte-cn-bili", game="异环", name="B站官方动态 · 异环",
            url="https://space.bilibili.com/3546636978489848", region="CN",
        ))
        db.add(Announcement(
            id=1, source_key="nte-cn-bili", external_id="bili-dyn-1279812467280576535",
            observed_at="2026-12-10T12:12:00+00:00",
        ))
        db.add(Announcement(
            id=2, source_key="nte-cn-bili", external_id="bili-dyn-lottery",
            observed_at="2026-12-10T12:12:00+00:00",
        ))
        db.flush()
        db.add(AnnouncementRevision(
            id=1, announcement_id=1, digest="recap-1",
            title="《异环》1.6版本前瞻特别节目回顾",
            body="发布日期：2026-12-09\n《异环》1.6版本「绯愿的终幕曲」将于12月17日版本更新后开启！",
            url="https://t.bilibili.com/1279812467280576535",
            observed_at="2026-12-10T12:12:00+00:00",
            content_kind="official_media",
            ocr_status="done",
            ocr_text=NTE_RECAP_IMAGE_BANNERS,
            ocr_images={"https://i0.hdslb.com/bfs/new_dyn/banners.jpg": NTE_RECAP_IMAGE_BANNERS},
        ))
        db.add(AnnouncementRevision(
            id=2, announcement_id=2, digest="lottery-1",
            title="互动抽奖",
            body="发布日期：2026-12-09\n转发抽奖",
            url="https://t.bilibili.com/99999",
            observed_at="2026-12-10T12:12:00+00:00",
            content_kind="official_media",
            ocr_status="done",
            ocr_text="活动海报图片",
            ocr_images={"https://i0.hdslb.com/bfs/new_dyn/lottery.jpg": "活动海报图片"},
        ))

    summary = run_bilibili_dynamics_review(engine, "nte")
    assert summary["published"] == 4
    assert summary["needs_review"] == 0

    with Session(engine) as db:
        events = db.scalars(select(Event).order_by(Event.starts_on, Event.id)).all()
        by_title = {ev.title: ev for ev in events}
        assert set(by_title) == {
            "「流彩理论」限定棋盘 · 妮夏",
            "「生命线」限定棋盘 · 伊洛伊",
            "「人偶的悖论」限定棋盘 · 绘莉",
            "「惑心请影」限定棋盘 · 残虹",
        }
        assert (by_title["「流彩理论」限定棋盘 · 妮夏"].starts_on, by_title["「流彩理论」限定棋盘 · 妮夏"].ends_on, by_title["「流彩理论」限定棋盘 · 妮夏"].ends_at) == (
            date(2026, 12, 17), date(2027, 1, 7), "05:59",
        )
        assert (by_title["「生命线」限定棋盘 · 伊洛伊"].starts_on, by_title["「生命线」限定棋盘 · 伊洛伊"].ends_on, by_title["「生命线」限定棋盘 · 伊洛伊"].ends_at) == (
            date(2026, 12, 17), date(2027, 1, 7), None,
        )
        assert (by_title["「人偶的悖论」限定棋盘 · 绘莉"].starts_on, by_title["「人偶的悖论」限定棋盘 · 绘莉"].ends_on, by_title["「人偶的悖论」限定棋盘 · 绘莉"].ends_at) == (
            date(2027, 1, 7), date(2027, 1, 28), "05:59",
        )
        assert (by_title["「惑心请影」限定棋盘 · 残虹"].starts_on, by_title["「惑心请影」限定棋盘 · 残虹"].ends_on, by_title["「惑心请影」限定棋盘 · 残虹"].ends_at) == (
            date(2027, 1, 7), date(2027, 1, 28), "05:59",
        )
        lottery_batches = db.scalars(
            select(EventProposalBatch).where(
                EventProposalBatch.announcement_revision_id == 2,
                EventProposalBatch.extractor == "bilibili-dynamic-ocr-v1",
            )
        ).all()
        assert lottery_batches == []
    engine.dispose()
