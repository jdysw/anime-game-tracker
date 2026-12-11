from datetime import date
from types import SimpleNamespace

import pytest

from workers.collectors.mihoyo import article_snapshot
from workers.mihoyo_review import official_candidates
from workers.tasks import scheduled_collections


def test_official_news_canonical_id_and_html():
    url = "https://sr.mihoyo.com/news"
    data = {"iInfoId": 123, "sChanId": ["257"], "sTitle": "测试", "sContent": "<p>第一段</p><p>第二段</p>"}
    item = article_snapshot(data, 123, url, (257, 258))
    assert (item.url, item.content_kind, item.body) == (url + "/123", "official_article", "第一段\n第二段")
    with pytest.raises(ValueError):
        article_snapshot(data, 123, url, (279, 280))


def test_version_start_and_estimate_are_not_the_same_as_a_deadline():
    body = "■更新时间\n2026/12/02 06:00开始，预计5个小时完成。\n●更新时间：4.7版本更新后"
    result, = official_candidates("4.7版本更新说明", body)
    assert result["start"]["clock"] == "06:00"
    assert result["end"] is None


def test_explicit_activity_range_and_relative_time():
    result, = official_candidates("样例活动说明", "【活动时间】\n2026/12/23 10:00（服务器时间）~2027/01/12 03:59（服务器时间）")
    assert result["end"]["day"] == "2027-01-12"
    pending, = official_candidates("样例活动说明", "【活动时间】\n3.4版本更新后~2027/01/12 03:59")
    assert pending["start"] is None
    assert set(scheduled_collections(0, 0, 60, 1800)) == {"starrail-cn-archive", "zzz-cn-archive"}


def test_version_anchored_relative_activity_and_inline_time():
    versions = [SimpleNamespace(id=15, title="3.4版本「长日终尽」更新公告", starts_on=date(2026, 12, 2))]
    anchored, = official_candidates("「点映返礼」活动说明", "【活动时间】\n3.4版本更新后 ~ 2027/01/13 05:59", versions)
    assert anchored["start"]["day"] == "2026-12-02"
    assert anchored["start"]["anchored_event_id"] == 15
    assert anchored["end"]["day"] == "2027-01-13"
    inline, = official_candidates(
        "3.4版本限时频段",
        "亲爱的绳匠：\n本期代理人与音擎调频活动时间为：3.4版本更新后 ~ 2027/01/12 14:59，包含如下内容：",
        versions,
    )
    assert inline["start"]["day"] == "2026-12-02"
    assert inline["end"]["clock"] == "14:59"


def test_starrail_multi_banner_warp_extraction():
    body = (
        "亲爱的开拓者：\n"
        "限定5星角色「星神★阿哈（欢愉•量子）」与限定5星光锥「当第一声『阿哈』响起（欢愉）」跃迁成功概率限时提升，跃迁时间为 2026/11/11 4.7版本更新后 - 2026/12/22 15:00。\n"
        "限定5星角色「黄泉（虚无•雷）」「景元（智识•雷）」与限定5星光锥「行于流逝的岸（虚无）」「拂晓之前（智识）」将会返场，跃迁时间为 2026/12/02 12:00 - 2026/12/22 15:00。\n"
        "▌「愚戏众星」「流光定影•当第一声『阿哈』响起」活动跃迁\n"
        "● 「愚戏众星」角色活动跃迁期间，限定5星角色「星神★阿哈（欢愉•量子）」跃迁成功概率限时提升。\n"
        "● 「流光定影•当第一声『阿哈』响起」光锥活动跃迁期间，限定5星光锥「当第一声『阿哈』响起（欢愉）」跃迁成功概率限时提升。\n"
        "▌「铭心之萃•黄泉」「真意之汇•行于流逝的岸」活动跃迁\n"
        "● 「铭心之萃•黄泉」角色活动跃迁期间，限定5星角色「黄泉（虚无•雷）」跃迁成功概率限时提升。\n"
        "● 「真意之汇•行于流逝的岸」光锥活动跃迁期间，限定5星光锥「行于流逝的岸（虚无）」跃迁成功概率限时提升。\n"
        "▌「铭心之萃•景元」「真意之汇•拂晓之前」活动跃迁\n"
        "● 「铭心之萃•景元」角色活动跃迁期间，限定5星角色「景元（智识•雷）」跃迁成功概率限时提升。\n"
        "● 「真意之汇•拂晓之前」光锥活动跃迁期间，限定5星光锥「拂晓之前（智识）」跃迁成功概率限时提升。\n"
        "▌活动跃迁详细规则\n"
    )
    items = official_candidates("4.7版本活动跃迁（其二）", body)
    assert [(item["title"], item["start"]["day"], item["start"]["clock"], item["end"]["day"]) for item in items] == [
        ("「愚戏众星」角色活动跃迁 · 星神★阿哈", "2026-11-11", None, "2026-12-22"),
        ("「流光定影」光锥活动跃迁 · 当第一声『阿哈』响起", "2026-11-11", None, "2026-12-22"),
        ("「铭心之萃」角色活动跃迁 · 黄泉（复刻）", "2026-12-02", "12:00", "2026-12-22"),
        ("「真意之汇」光锥活动跃迁 · 行于流逝的岸（复刻）", "2026-12-02", "12:00", "2026-12-22"),
        ("「铭心之萃」角色活动跃迁 · 景元（复刻）", "2026-12-02", "12:00", "2026-12-22"),
        ("「真意之汇」光锥活动跃迁 · 拂晓之前（复刻）", "2026-12-02", "12:00", "2026-12-22"),
    ]


def test_zzz_banner_splits_agents_and_engines_into_individual_pools():
    from datetime import date
    from types import SimpleNamespace

    body = (
        "亲爱的绳匠：\n"
        "本期代理人与音擎调频活动时间为：3.4版本更新后 ~ 2027/01/12 14:59，包含如下内容：\n"
        "活动期间，限定S级代理人[挽昼(燎源·锋御)]、[知更鸟(以太·防护)]的调频获取概率将大幅提升！\n"
        "活动期间，限定S级音擎[蜃炎梦火(锋御))]、[星韵流彩(防护)]的调频获取概率将大幅提升！\n"
    )
    versions = [SimpleNamespace(id=15, title="3.4版本「长日终尽」更新公告", starts_on=date(2026, 12, 2))]
    items = official_candidates("3.4版本限时频段", body, versions)
    assert [item["title"] for item in items] == [
        "3.4版本独家频段 · 挽昼",
        "3.4版本音擎频段 · 蜃炎梦火",
        "3.4版本独家频段 · 知更鸟",
        "3.4版本音擎频段 · 星韵流彩",
    ]
    assert "限定S级代理人[挽昼(燎源·锋御)]" in items[0]["title_quote"]
    assert "限定S级音擎[蜃炎梦火(锋御))]" in items[1]["title_quote"]


def test_starrail_warp_without_up_characters_is_not_auto_published():
    body = "【活动时间】\n2026/12/02 12:00 - 2026/12/22 15:00\n详情请查看游戏内公告。"
    items = official_candidates("4.7版本活动跃迁（其二）", body)
    assert len(items) == 1
    assert items[0]["start"] is None
    assert "UP" in items[0]["automation_note"]
