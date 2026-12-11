import asyncio
import json
from datetime import date

import httpx
import pytest

from workers.collectors.official_pages import ArchiveUnavailable
from workers.collectors.starrail_special import (
    discover_topic_links, mi18n_url, parse_topic, picture_opening, resolve_qr_topic, topic_payload,
)
from workers.mihoyo_review import official_candidates
from workers.ocr_recap_extract import extract_starrail_recap_previews

TOPIC = "https://act.mihoyo.com/puzzle/hkrpg/e20261204version_958882571e"
CN = TOPIC + "/index.html?game_biz=hkrpg_cn"


def test_official_qr_redirect_never_requests_an_unapproved_target():
    seen = []

    def handle(request):
        seen.append(str(request.url))
        target = CN if request.url.path == "/official" else "https://example.test/other"
        return httpx.Response(302, headers={"Location": target})

    async def verify():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            assert await resolve_qr_topic(client, "https://mhyurl.cn/official") == CN
            assert await resolve_qr_topic(client, "https://mhyurl.cn/other") is None

    asyncio.run(verify())
    assert seen == ["https://mhyurl.cn/official", "https://mhyurl.cn/other"]
    assert discover_topic_links(f'<a href="{CN}">专题</a>') == [CN]


def test_topic_config_rejects_stale_template_entries_and_accepts_current_version_entries():
    picture = "https://act-webstatic.mihoyo.com/puzzle/hkrpg/example-banner.jpg"
    stale_pool = {"name": "第一期活动跃迁", "role": "「无我所忆」角色活动跃迁",
                  "roleInfo": "限定5星角色「长夜月（记忆•冰）」", "cone": "「流光定影」光锥活动跃迁",
                  "coneInfo": "限定5星光锥「致长夜的星光（记忆）」", "pic": picture,
                  "time": "3.6版本更新后 - 2025/10/15 11:59"}
    stale_doc = {"baseInfo": {"bizList": ["hkrpg_cn"], "head": {"seoTitle": "星穹铁道4.8版本专题展示页"}},
                 "h5": {"nodes": [{"options": {"treeData": [{"pageData": {"poolList": [stale_pool]}}]}}]}}
    stale_js = "window.PUZZLE_CONFIG_example = " + json.dumps(stale_doc, ensure_ascii=False)
    observed = date(2026, 12, 11)
    stale_row = parse_topic(stale_js, CN, observed, expected_version="4.8")
    stale_payload = topic_payload(stale_row.body)
    assert stale_payload["pools"] == []
    assert stale_payload["stale_pool_entries_skipped"] == 1
    assert "长夜月" not in stale_row.body

    fresh_pool = {"name": "第一期活动跃迁", "role": "「晴音和鸣」角色活动跃迁",
                  "roleInfo": "限定5星角色「知更鸟·晴歌（同谐•物理）」", "cone": "「溯回忆象」光锥活动跃迁",
                  "coneInfo": "限定5星光锥「你将起身歌唱（同谐）」", "pic": picture,
                  "time": "4.8版本更新后 - 2027/01/13 11:59"}
    fresh_doc = {"baseInfo": {"bizList": ["hkrpg_cn"], "head": {"seoTitle": "星穹铁道4.8版本专题展示页"}},
                 "h5": {"nodes": [{"options": {"treeData": [{"pageData": {"poolList": [fresh_pool]}}]}}]}}
    fresh_js = "window.PUZZLE_CONFIG_example = " + json.dumps(fresh_doc, ensure_ascii=False)
    fresh_row = parse_topic(fresh_js, CN, observed, expected_version="4.8")
    assert fresh_row.content_kind == "official_media"
    assert fresh_row.body.splitlines()[-1] == picture
    assert {item["target"] for item in topic_payload(fresh_row.body)["pools"]} == {"知更鸟·晴歌", "你将起身歌唱"}
    assert picture_opening("跃迁时间：2025/10/15 12:00 - 2025/11/04 15:00", observed) is None
    assert picture_opening("跃迁时间：2026/12/23 12:00 - 2027/01/13 11:59", observed) == observed.replace(day=23).isoformat()
    with pytest.raises(ArchiveUnavailable, match="版本"):
        parse_topic(fresh_js, CN, observed, expected_version="4.9")


def test_starrail_recap_ocr_extracts_all_eight_banners_and_phases():
    title = "《崩坏：星穹铁道》4.8版本「来自胶卷的旅客」前瞻特别节目回顾长图"
    ocr = "\n".join([
        "活动跃迁情报",
        "深海勿扰&流光定影",
        "持续整个4.8版本",
        "艾莲",
        "雨天请勿排班",
        "芳华绝耀&流光定影",
        "持续整个4.8版本",
        "耀嘉音",
        "闪亮如她",
        "晴音和鸣&溯回忆象",
        "第一期活动跃迁",
        "知更鸟·晴歌",
        "你将起身歌唱",
        "激浪跃金&溯回忆象",
        "第二期活动跃迁",
        "砂金·戏浪",
        "向浪花掷下盛夏",
        "4星角色&4星光锥",
    ])
    pools = extract_starrail_recap_previews(title, ocr)
    assert len(pools) == 8
    assert [(p["phase"], p["pool"], p["title"]) for p in pools] == [
        ("", "role", "「深海勿扰」角色活动跃迁 · 艾莲"),
        ("", "weapon", "「流光定影」光锥活动跃迁 · 雨天请勿排班"),
        ("", "role", "「芳华绝耀」角色活动跃迁 · 耀嘉音"),
        ("", "weapon", "「流光定影」光锥活动跃迁 · 闪亮如她"),
        ("上半", "role", "「晴音和鸣」角色活动跃迁 · 知更鸟·晴歌"),
        ("上半", "weapon", "「溯回忆象」光锥活动跃迁 · 你将起身歌唱"),
        ("下半", "role", "「激浪跃金」角色活动跃迁 · 砂金·戏浪"),
        ("下半", "weapon", "「溯回忆象」光锥活动跃迁 · 向浪花掷下盛夏"),
    ]


def test_mihoyo_version_release_announcement_parses_official_launch_date():
    title = "《崩坏：星穹铁道》4.8版本「来自胶卷的旅客」将于2026年12月23日上线，感谢开拓者的支持与陪伴~"
    body = f"发布日期：2026-12-11\n{title}\n兑换码将于2026年12月14日00:00:00失效"
    result = official_candidates(title, body)
    assert len(result) == 1
    assert result[0]["kind"] == "version"
    assert result[0]["title"] == "4.8版本「来自胶卷的旅客」"
    assert result[0]["start"]["day"] == "2026-12-23"

    livestream = "《崩坏：星穹铁道》4.8版本「来自胶卷的旅客」前瞻特别节目将于2026年12月11日19:30正式播出。"
    assert official_candidates(livestream, livestream) == []


def test_topic_config_overlays_mi18n_and_extracts_exact_pool_windows():
    picture = "https://act-webstatic.mihoyo.com/puzzle/hkrpg/example-banner.jpg"
    stale_entry = {
        "name": "第一期活动跃迁", "role": "「无我所忆」角色活动跃迁",
        "roleInfo": "限定5星角色「长夜月（记忆•冰）」", "cone": "「流光定影」光锥活动跃迁",
        "coneInfo": "限定5星光锥「致长夜的星光（记忆）」", "pic": picture,
        "time": "3.6版本更新后 - 2025/10/15 11:59",
    }
    doc = {
        "baseInfo": {
            "bizList": ["hkrpg_cn"],
            "head": {"seoTitle": "《崩坏：星穹铁道》4.8版本专题展示页现已上线"},
            "mi18n": {"enable": True, "key": "m20261123hy5i5pshz4"},
        },
        "h5": {"nodes": [{"options": {"treeData": [{"pageData": {"poolList": [stale_entry, stale_entry, stale_entry]}}]}}]},
    }
    js = "window.PUZZLE_CONFIG_example = " + json.dumps(doc, ensure_ascii=False)
    assert mi18n_url(js) == "https://webstatic.mihoyo.com/admin/mi18n/hkrpg_cn/m20261123hy5i5pshz4/m20261123hy5i5pshz4-zh-cn.json"

    mi18n = {
        "poolList_name_1": "第一期活动跃迁",
        "poolList_time_1": "2026/12/23 4.8版本更新后 - 2027/02/01 03:59",
        "poolList_role_1": "「深海勿扰」角色活动跃迁",
        "poolList_roleInfo_1": "角色活动跃迁期间，限定5星角色「艾莲（毁灭•冰）」跃迁成功概率限时提升。",
        "poolList_cone_1": "「流光定影•雨天请勿排班」光锥活动跃迁",
        "poolList_coneInfo_1": "光锥活动跃迁期间，限定5星光锥「雨天请勿排班（毁灭）」跃迁成功概率限时提升。",
        "poolList_name_2": "第一期活动跃迁",
        "poolList_time_2": "2026/12/23 4.8版本更新后 - 2027/01/13 11:59",
        "poolList_role_2": "「晴音和鸣」角色活动跃迁",
        "poolList_roleInfo_2": "角色活动跃迁期间，限定5星角色「知更鸟•晴歌（记忆•风）」跃迁成功概率限时提升。",
        "poolList_cone_2": "「溯回忆象•你将起身歌唱」光锥活动跃迁",
        "poolList_coneInfo_2": "光锥活动跃迁期间，限定5星光锥「你将起身歌唱（记忆）」跃迁成功概率限时提升。",
        "poolList_name_3": "第二期活动跃迁",
        "poolList_time_3": "2027/01/13 12:00 - 2027/02/01 03:59",
        "poolList_role_3": "「激浪跃金」角色活动跃迁",
        "poolList_roleInfo_3": "角色活动跃迁期间，限定5星角色「砂金•戏浪（欢愉•量子）」跃迁成功概率限时提升。",
        "poolList_cone_3": "「溯回忆象•向浪花掷下盛夏」光锥活动跃迁",
        "poolList_coneInfo_3": "光锥活动跃迁期间，限定5星光锥「向浪花掷下盛夏（欢愉）」跃迁成功概率限时提升。",
    }
    row = parse_topic(js, CN, date(2026, 12, 11), expected_version="4.8", mi18n=mi18n)
    pools = topic_payload(row.body)["pools"]
    assert [(p["phase"], p["pool"], p["title"], p["starts_on"], p["starts_at"], p["ends_on"], p["ends_at"]) for p in pools] == [
        ("", "role", "「深海勿扰」角色活动跃迁 · 艾莲", "2026-12-23", None, "2027-02-01", "03:59"),
        ("", "weapon", "「流光定影」光锥活动跃迁 · 雨天请勿排班", "2026-12-23", None, "2027-02-01", "03:59"),
        ("上半", "role", "「晴音和鸣」角色活动跃迁 · 知更鸟·晴歌", "2026-12-23", None, "2027-01-13", "11:59"),
        ("上半", "weapon", "「溯回忆象」光锥活动跃迁 · 你将起身歌唱", "2026-12-23", None, "2027-01-13", "11:59"),
        ("下半", "role", "「激浪跃金」角色活动跃迁 · 砂金·戏浪", "2027-01-13", "12:00", "2027-02-01", "03:59"),
        ("下半", "weapon", "「溯回忆象」光锥活动跃迁 · 向浪花掷下盛夏", "2027-01-13", "12:00", "2027-02-01", "03:59"),
    ]
