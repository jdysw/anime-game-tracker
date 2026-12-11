import re
from datetime import date

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from apps.api.db import Base
from apps.api.models import Announcement, AnnouncementRevision, Event, EventProposalBatch, EventProposalReview, Source
from workers.bilibili_dynamics_review import run_bilibili_dynamics_review
from workers.collectors.bilibili_dynamics import BILIBILI_DYNAMIC_UIDS
from workers.ocr_recap_extract import (
    OCR_RECAP_PROFILES,
    OcrRecapProfile,
    extract_profile_banners,
    ocr_recap_candidates,
)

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


def test_generic_ocr_recap_profile_extracts_multiple_cards():
    profile = OcrRecapProfile(
        section_header="限时剧目",
        card_marker_re=re.compile(r"^[+、\s]*限时剧目[+、\s]*$"),
        section_stop_re=re.compile(r"^版本福利"),
        title_template="「{pool}」限时剧目 · {target}",
    )
    ocr_text = "\n".join([
        "限时剧目",
        "夜雾长街",
        "+限时剧目+",
        "诺瓦",
        "12月18日版本更新后-1月8日04:59",
        "银冠序曲",
        "限时剧目",
        "菲林",
        "1月8日05:00-1月29日04:59",
        "版本福利",
    ])
    candidates = extract_profile_banners(profile, "1.2版本前瞻回顾长图", ocr_text, date(2026, 12, 10))
    assert [c["title"] for c in candidates] == [
        "「夜雾长街」限时剧目 · 诺瓦",
        "「银冠序曲」限时剧目 · 菲林",
    ]
    assert candidates[0]["start"]["day"] == "2026-12-18"
    assert candidates[0]["end"]["day"] == "2027-01-08"
    assert candidates[1]["start"]["day"] == "2027-01-08"
    assert candidates[1]["end"]["day"] == "2027-01-29"


def test_all_bilibili_games_registered_and_multi_section_extraction():
    assert set(OCR_RECAP_PROFILES) == set(BILIBILI_DYNAMIC_UIDS)

    genshin_ocr = "\n".join([
        "7.3版本前瞻特别节目回顾",
        "角色活动祈愿",
        "「华黍由仪」",
        "兹白",
        "12月16日版本更新后-1月6日14:59",
        "神铸赋形",
        "单手剑·朏魄含光 / 弓·霜结的誓金枝",
        "12月16日版本更新后-1月6日14:59",
        "版本福利",
    ])
    candidates = ocr_recap_candidates(
        "genshin", "7.3版本前瞻特别节目回顾", genshin_ocr, observed_day=date(2026, 12, 10),
    )
    assert [c["title"] for c in candidates] == [
        "「华黍由仪」祈愿 · 兹白",
        "「神铸赋形」祈愿 · 单手剑·朏魄含光 / 弓·霜结的誓金枝",
    ]
    assert all(c["start"]["day"] == "2026-12-16" and c["end"]["day"] == "2027-01-06" for c in candidates)

    undated = "\n".join([
        "角色活动跃迁",
        "「星神归来」",
        "星神",
        "版本福利",
    ])
    assert ocr_recap_candidates("starrail", "4.8版本前瞻回顾", undated, observed_day=date(2026, 12, 10)) == []


def test_generic_ocr_does_not_inherit_the_next_pools_window():
    text = "\n".join([
        "限时剧目", "夜雾长街", "+限时剧目+", "诺瓦", "银冠序曲", "限时剧目",
        "菲林", "1月8日05:00-1月29日04:59", "版本福利",
    ])
    first, second = ocr_recap_candidates(
        "silverpalace", "1.2版本前瞻回顾长图", text, observed_day=date(2026, 12, 10),
    )
    assert first["start"] is None and first["end"] is None
    assert second["start"]["day"] == "2027-01-08"
def test_nte_recaps_extract_activity_dates_and_keep_branding_out():
    from workers.ocr_recap_extract import nte_recap_activity_candidates

    text = "\n".join([
        "全新版本活动", "异象竞逐", "NEVERNESSTOEVERNESS",
        "2026年12月17日版本更新后~2027年1月28日05：59:59", "奖励预览",
        "活力焕能", "2026年12月21日05：00~2027年1月4日04：59:59",
        "版本福利", "兑换码", "2026年12月11日05：00~2027年1月4日04：59:59",
    ])
    rows = nte_recap_activity_candidates("1.6版本前瞻回顾", text)
    assert [row["title"] for row in rows] == ["「异象竞逐」", "「活力焕能」"]
    assert rows[0]["start"]["clock"] is None
    assert rows[1]["end"]["clock"] == "04:59"
def test_nte_weapon_time_above_card_does_not_fill_broken_ocr_date():
    from workers.ocr_recap_extract import nte_recap_weapon_candidates, nte_recap_weapon_cards

    text = "\n".join([
        "弧盘研募计划", "TIME12月17日版本更新后-1月7日05：59", "弧盘研募计划",
        "特刊的抽取次数与保底机制相互共享", "启门特刊", "错误的门",
        "TIME1月7日更新维护后-1月2日日05：59", "弧盘研募计划", "花礼特刊", "花礼剧场",
        "全新角色互动",
    ])
    title = "异环1.6版本前瞻回顾"
    assert len(nte_recap_weapon_cards(title, text)) == 2
    item, = nte_recap_weapon_candidates(title, text, observed_day=date(2026, 12, 10))
    assert item["title"] == "「启门特刊」弧盘研募 · 错误的门"
    assert item["end"]["day"] == "2027-01-07"
def test_nte_weapon_parser_preserves_symbolic_names_and_grounded_aliases():
    from workers.ocr_recap_extract import nte_recap_weapon_candidates

    text = "\n".join([
        "弧盘研募计划", "TIME12月17日版本更新后-1月7日05：59", "终局特刊", "E8=Q#",
        "TIME1月7日更新维护后-1月28日05:59", "摄心特刊", "噬心谁刃", "全新角色互动",
    ])
    rows = nte_recap_weapon_candidates("1.6版本前瞻回顾", text, observed_day=date(2026, 12, 10))
    assert [row["title"] for row in rows] == ["「终局特刊」弧盘研募 · E8=Q#", "「摄心特刊」弧盘研募 · 噬心诡刃"]
    assert rows[-1]["title_quote"] == "摄心特刊\n噬心谁刃"


def test_wuwa_40_version_release_and_collab_rerun_ocr_banners():
    from types import SimpleNamespace
    from apps.api.game_registry import infer_pool_type
    from workers.cn_games_review import cn_official_candidates

    ver_body = "发布日期：2026-12-11\n#鸣潮4.0版本#\n《鸣潮：永明的烬焰》全新年度篇章12月22日正式开启！"
    ver_items = cn_official_candidates("《鸣潮》4.0版本内容前瞻", ver_body, observed_day=date(2026, 12, 11))
    assert len(ver_items) == 1
    assert ver_items[0]["kind"] == "version"
    assert ver_items[0]["title"] == "4.0版本「永明的烬焰」"
    assert ver_items[0]["start"]["day"] == "2026-12-22"

    ocr = "\n".join([
        "联动返场资讯",
        "开放时间",
        "4.0版本更新后~2027年2月1日11:59(服务器时间)",
        "联动唤取开放期间，5星角色「露西」4星角色「炽霞」唤取概率限时提升！",
        "「梦行于月畔」角色联动唤取",
        "联动唤取开放期间，5星角色「丽贝卡」4星角色「炽霞」唤取概率限时提升！",
        "「怒炽中重燃」角色联动唤取",
        "「蜃影」武器联动唤取",
        "「碎骨」武器联动唤取",
    ])
    v40 = SimpleNamespace(id=999, title="4.0版本「永明的烬焰」", starts_on=date(2026, 12, 22))
    banners = ocr_recap_candidates(
        "wuwa",
        "《鸣潮》× 《赛博朋克：边缘行者》联动唤取返场资讯",
        ocr,
        versions=[v40],
        observed_day=date(2026, 12, 11),
    )
    assert [(b["title"], b["start"]["day"], b["end"]["day"], b["end"]["clock"]) for b in banners] == [
        ("「梦行于月畔」角色联动唤取 · 露西（复刻）", "2026-12-22", "2027-02-01", "11:59"),
        ("武器联动唤取 · 蜃影（复刻）", "2026-12-22", "2027-02-01", "11:59"),
        ("「怒炽中重燃」角色联动唤取 · 丽贝卡（复刻）", "2026-12-22", "2027-02-01", "11:59"),
        ("武器联动唤取 · 碎骨（复刻）", "2026-12-22", "2027-02-01", "11:59"),
    ]
    assert infer_pool_type("鸣潮", "武器联动唤取 · 蜃影（复刻）") == "weapon"
    assert infer_pool_type("鸣潮", "「梦行于月畔」角色联动唤取 · 露西（复刻）") == "role"
