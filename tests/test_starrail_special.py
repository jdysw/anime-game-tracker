import asyncio
import json
from datetime import date

import httpx
import pytest

from workers.collectors.official_pages import ArchiveUnavailable
from workers.collectors.starrail_special import discover_topic_links, parse_topic, picture_opening, resolve_qr_topic, topic_payload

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


def test_topic_config_ignores_stale_template_dates_and_keeps_relevant_poster():
    picture = "https://act-webstatic.mihoyo.com/puzzle/hkrpg/example-banner.jpg"
    pool = {"name": "第一期活动跃迁", "role": "「无我所忆」角色活动跃迁",
            "roleInfo": "限定5星角色「长夜月（记忆•冰）」", "cone": "「流光定影」光锥活动跃迁",
            "coneInfo": "限定5星光锥「致长夜的星光（记忆）」", "pic": picture,
            "time": "3.6版本更新后 - 2025/10/15 11:59"}
    doc = {"baseInfo": {"bizList": ["hkrpg_cn"], "head": {"seoTitle": "星穹铁道4.8版本专题展示页"}},
           "h5": {"nodes": [{"options": {"treeData": [{"pageData": {"poolList": [pool]}}]}}]}}
    js = "window.PUZZLE_CONFIG_example = " + json.dumps(doc, ensure_ascii=False)
    observed = date(2026, 12, 11)
    row = parse_topic(js, CN, observed, expected_version="4.8")
    assert row.content_kind == "official_media"
    assert row.body.splitlines()[-1] == picture
    assert "2025/10/15" not in row.body
    assert {item["target"] for item in topic_payload(row.body)["pools"]} == {"长夜月", "致长夜的星光"}
    assert picture_opening("跃迁时间：2025/10/15 12:00 - 2025/11/04 15:00", observed) is None
    assert picture_opening("跃迁时间：2026/12/23 12:00 - 2027/01/13 11:59", observed) == observed.replace(day=23).isoformat()
    with pytest.raises(ArchiveUnavailable, match="版本"):
        parse_topic(js, CN, observed, expected_version="4.9")
