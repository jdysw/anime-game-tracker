import json

from apps.api.main import extract_icon_url
from workers.collectors.taptap_launches import parse_taptap_upcoming_html
from workers.taptap_review import taptap_launch_candidates
from workers.tasks import scheduled_collections


def test_taptap_upcoming_parses_anime_and_watchlist_launches():
    nuxt = [
        {"id": 1, "game_id": 2, "sub_event_type_title": 3, "app_card_info": 4, "start_time": 5, "is_date_only": 6},
        9001,
        383874,
        "首发",
        {"title": 7, "tags": 8, "icon": {"medium_url": 20}},
        1799974937,  # 2027-01-15 09:02 Asia/Shanghai
        False,
        "无限大",
        [9],
        {"value": 10},
        "开放世界",
        {"id": 12, "game_id": 13, "sub_event_type_title": 3, "app_card_info": 14, "start_time": 15, "is_date_only": 6},
        9002,
        824115,
        {"title": 16, "tags": 17},
        1798110480,
        "三国志：王道天下",
        [18],
        {"value": 19},
        "SLG",
        "https://img-tc.tapimg.com/market/images/ananta.png/_tap_appicon_m.jpg",
    ]
    ld = json.dumps({
        "@type": "Event",
        "name": "无限大",
        "url": "https://www.taptap.cn/app/383874",
        "description": "都市开放世界RPG，2027年1月15日全球上线",
    }, ensure_ascii=False)
    html = (
        f'<html><body>'
        f'<script type="application/ld+json">{ld}</script>'
        f'<script id="__NUXT_DATA__" type="application/json">{json.dumps(nuxt, ensure_ascii=False)}</script>'
        f'</body></html>'
    )
    items = parse_taptap_upcoming_html(html)
    assert len(items) == 1
    assert items[0].title == "《无限大》首发"
    assert items[0].external_id == "383874-2027-01-15"
    assert "开服时间：2027-01-15 09:02（北京时间）" in items[0].body
    assert extract_icon_url(items[0].body) == "https://img-tc.tapimg.com/market/images/ananta.png/_tap_appicon_m.jpg"

    cands = taptap_launch_candidates(items[0].title, items[0].body)
    assert len(cands) == 1
    assert (cands[0]["kind"], cands[0]["start"]["day"], cands[0]["start"]["clock"]) == (
        "launch", "2027-01-15", "09:02",
    )
    assert "taptap-cn-launches-archive" in scheduled_collections(0, taptap_launches_interval=3600)
