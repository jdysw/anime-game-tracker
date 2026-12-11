import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from apps.api.db import Base
from apps.api.models import Announcement, AnnouncementRevision, Event, EventProposalBatch, Source
from apps.api.title_normalization import normalize_event_title, validate_event_title
from workers.publishers.review import ReviewRequest, review_candidate


@pytest.mark.parametrize(
    ("game", "kind", "raw", "expected"),
    [
        # 1. 开服 (launch): {游戏名} · {开服意图}
        ("蓝色星原：旅谣", "launch", "《蓝色星原：旅谣》首发", "蓝色星原：旅谣 · 首发"),
        ("白银之城", "launch", "白银之城公测开服", "白银之城 · 公测开服"),
        ("异人之下", "launch", "《异人之下》首发！", "异人之下 · 首发"),
        # 2. 版本更新 (version)
        ("原神", "version", "「坏灭肇始之时」7.2版本更新说明", "7.2版本「坏灭肇始之时」"),
        ("崩坏：星穹铁道", "version", "4.7版本「此刻，将群星付之一笑」版本更新说明", "4.7版本「此刻，将群星付之一笑」"),
        ("绝区零", "version", "3.4版本「长日终尽」更新公告", "3.4版本「长日终尽」"),
        ("重返未来：1999", "version", "4.1「亚特兰蒂斯谋杀案」版本更新维护公告", "4.1版本「亚特兰蒂斯谋杀案」"),
        ("异环", "version", "1.5版本「致电，空想迷数」版本更新", "1.5版本「致电，空想迷数」"),
        ("鸣潮", "version", "《鸣潮》3.8版本更新维护预告", "3.8版本更新"),
        ("最终幻想14", "version", "7.59版本更新（预计）", "7.59版本更新（预计）"),
        ("明日方舟：终末地", "version", "「穿越甚大蘑境与你相逢」版本更新说明", "「穿越甚大蘑境与你相逢」版本更新"),
        ("明日方舟", "version", "[明日方舟]12月02日06:00版本更新停机维护公告", "12月02日 版本更新停机维护"),
        ("异环", "version", "《异环》11月26日停服维护公告", "11月26日 停服维护"),
        # 3. 前瞻直播 (livestream)
        ("原神", "livestream", "原神7.3版本前瞻特别节目", "7.3版本前瞻特别节目"),
        ("异环", "livestream", "《异环》1.6前瞻特别节目", "1.6版本前瞻特别节目"),
        ("鸣潮", "livestream", "《鸣潮》4.0版本前瞻通讯", "4.0版本前瞻通讯"),
        ("白银之城", "livestream", "《白银之城》公测前瞻特别节目", "公测前瞻特别节目"),
        ("最终幻想14", "livestream", "第94期制作人来信转播 12月4日上演！", "第94期制作人来信转播"),
        # 4. 卡池 (banner)
        ("原神", "activity", "「华黍由仪」祈愿：「驹隙隐泉·兹白(岩)」概率UP！", "「华黍由仪」祈愿 · 驹隙隐泉·兹白(岩)"),
        (
            "原神",
            "activity",
            "「神铸赋形」祈愿：「单手剑·朏魄含光」「弓·霜结的誓金枝」概率UP！",
            "「神铸赋形」祈愿 · 单手剑·朏魄含光 / 弓·霜结的誓金枝",
        ),
        ("原神", "activity", "「炎天铸名」祈愿：集录祈愿开启！", "「炎天铸名」祈愿 · 集录祈愿"),
        ("明日方舟", "activity", "【惊奇幻想夜】限时寻访 · 莫菲丝", "「惊奇幻想夜」限时寻访 · 莫菲丝"),
        (
            "崩坏：星穹铁道",
            "activity",
            "4.7版本活动跃迁 · 黄泉 / 丹恒•饮月 / 景元 返场",
            "4.7版本活动跃迁 · 黄泉 / 丹恒·饮月 / 景元（复刻）",
        ),
        ("明日方舟", "activity", "「现实之上六百米」限时寻访复刻 · 娜斯提", "「现实之上六百米」限时寻访 · 娜斯提（复刻）"),
        ("异环", "activity", "返场限定棋盘 · 卡厄斯", "限定棋盘 · 卡厄斯（复刻）"),
        ("重返未来：1999", "activity", "「湖的涟漪」限时征集：自选 1 位 6★", "「湖的涟漪」限时征集 · 自选 1 位 6★"),
        # 5. 限时活动 (activity)
        ("原神", "activity", "「灵圣纪行」活动说明", "「灵圣纪行」"),
        ("崩坏：星穹铁道", "activity", "「位面分裂」活动：位面饰品限时双倍掉落", "「位面分裂」 · 位面饰品限时双倍掉落"),
        ("鸣潮", "activity", "[第二索拉：未名之梦]", "「第二索拉：未名之梦」"),
        ("明日方舟", "activity", "[活动预告]SideStory「雪山降临1101」复刻即将开启", "SideStory「雪山降临1101」复刻"),
        ("明日方舟", "activity", "【冰原信使】&【时代】系列，新装限时上架", "「冰原信使」&「时代」系列，新装限时上架"),
        ("重返未来：1999", "activity", "「白岸的誓约」活动即将开启！可登录免费领取司辰全新仪表「学会致礼」。", "「白岸的誓约」"),
        ("重返未来：1999", "activity", "【爱丝琳 · 浮游】角色剧情活动即将开启！", "「爱丝琳·浮游」角色剧情活动"),
        ("重返未来：1999", "activity", "「众声漫游夜」现场原声专辑和主题音乐活动现已正式上线", "「众声漫游夜」现场原声专辑和主题音乐活动"),
        ("最终幻想14", "activity", "【季节活动】守护天节与奇妙的捉迷藏", "守护天节与奇妙的捉迷藏"),
        ("最终幻想14", "activity", "《FF14》x《FF16》联动复刻限时开启！", "《FF14》x《FF16》联动复刻"),
        ("重返未来：1999", "version", "《重返未来：1999》×《原子之心》联动版本更新维护公告", "《重返未来：1999》×《原子之心》联动版本更新维护"),
    ],
)
def test_normalize_event_title_is_consistent_and_idempotent(game, kind, raw, expected):
    normalized = normalize_event_title(game, kind, raw)
    assert normalized == expected
    assert normalize_event_title(game, kind, normalized) == expected
    assert validate_event_title(game, kind, normalized) == []


def test_review_gate_normalizes_valid_and_blocks_non_compliant_banner(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'gate.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as db, db.begin():
        db.add(Source(key="starrail-cn", name="星穹铁道国服官网", game="崩坏：星穹铁道", url="https://sr.mihoyo.com", region="CN"))
        ann = Announcement(source_key="starrail-cn", external_id="sr-test", observed_at="2026-12-06")
        db.add(ann)
        db.flush()
        rev = AnnouncementRevision(
            announcement_id=ann.id,
            title="4.7版本活动跃迁（其二）",
            body="活动时间：2026/12/02 12:00 - 2026/12/22 15:00",
            digest="d1",
            observed_at="2026-12-06",
            url="https://sr.mihoyo.com/news/1",
            content_kind="official_article",
        )
        db.add(rev)
        db.flush()
        batch = EventProposalBatch(
            announcement_revision_id=rev.id,
            extractor="test",
            model="test",
            created_at="2026-12-06T00:00:00+00:00",
            candidates=[
                {
                    "kind": "activity",
                    "title": "4.7版本活动跃迁（其二）",
                    "title_quote": "4.7版本活动跃迁（其二）",
                    "start": {"day": "2026-12-02", "clock": "12:00", "year_inferred": False, "quote": "2026/12/02 12:00 - 2026/12/22 15:00"},
                    "end": {"day": "2026-12-22", "clock": "15:00", "year_inferred": False, "quote": "2026/12/02 12:00 - 2026/12/22 15:00"},
                },
                {
                    "kind": "activity",
                    "title": "4.7版本活动跃迁 · 黄泉 / 景元 返场",
                    "title_quote": "4.7版本活动跃迁（其二）",
                    "start": {"day": "2026-12-02", "clock": "12:00", "year_inferred": False, "quote": "2026/12/02 12:00 - 2026/12/22 15:00"},
                    "end": {"day": "2026-12-22", "clock": "15:00", "year_inferred": False, "quote": "2026/12/02 12:00 - 2026/12/22 15:00"},
                },
            ],
        )
        db.add(batch)
        db.flush()
        batch_id = batch.id

    with pytest.raises(ValueError, match="不符合卡池规范"):
        review_candidate(engine, batch_id, 1, ReviewRequest(status="approved", reviewer="tester"))

    review_candidate(engine, batch_id, 2, ReviewRequest(status="approved", reviewer="tester"))
    with Session(engine) as db:
        ev = db.scalar(select(Event))
        assert ev is not None
        assert ev.title == "4.7版本活动跃迁 · 黄泉 / 景元（复刻）"
    engine.dispose()


def test_genshin_weapon_wish_normalization_preserves_other_titles():
    assert (
        normalize_event_title("原神", "activity", "「神铸赋形」武器祈愿 · 弓·银昼、双手剑·春潮")
        == "「神铸赋形」祈愿 · 弓·银昼 / 双手剑·春潮"
    )
    assert normalize_event_title("白银之城", "banner", "石中流火之谜 · 她心、炉芯") == "石中流火之谜 · 她心、炉芯"
    assert any("多卡池不应合并" in err for err in validate_event_title("异环", "activity", "限定棋盘 & 返场限定棋盘 · Exe / 卡厄斯"))
