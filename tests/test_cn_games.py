from workers.cn_games_review import cn_official_candidates
from workers.collectors.nte import parse_nte_article, parse_nte_index
from workers.collectors.re1999 import parse_re1999_payload
from workers.collectors.wuwa import parse_wuwa_article
from workers.tasks import scheduled_collections


def test_collectors_parse_official_payloads():
    wuwa = parse_wuwa_article({
        "articleId": 5779,
        "articleTitle": "「旧梦凋零的百合」3.8版本内容说明",
        "articleContent": "<p>维护时间：2026年11月12日 04:00 ~ 2026年11月12日 11:00</p>",
    })
    assert wuwa.external_id == "5779" and "2026年11月12日" in wuwa.body

    re_items = parse_re1999_payload({
        "code": 200,
        "data": {
            "pageData": [{
                "id": 104,
                "title": "4.1「亚特兰蒂斯谋杀案」版本更新维护公告",
                "content": "<p>【维护时间】</p><p>2026/11/5 6:00 - 2026/11/5 10:00</p>",
            }],
        },
    })
    assert len(re_items) == 1 and re_items[0].external_id == "104"

    nte_idx = parse_nte_index('var newsdataObj = {"pc": {"news": [{"title": "《异环》11月26日停服维护公告", "url": "/news/gamebroad/20261125/265226.html", "time": "2026-11-25"}]}};')
    assert nte_idx[0]["external_id"] == "265226"
    nte_item = parse_nte_article(
        "<html><body><h1>《异环》11月26日停服维护公告</h1><p>2026.11.25</p><p>11月26日06:00 - 11:00</p></body></html>",
        external_id="265226", title="《异环》11月26日停服维护公告",
        url="https://yh.wanmei.com/news/gamebroad/20261125/265226.html", pub_time="2026-11-25",
    )
    assert "11月26日06:00 - 11:00" in nte_item.body


def test_cn_games_auto_review_rules_and_schedule():
    re_c, = cn_official_candidates(
        "4.1「亚特兰蒂斯谋杀案」版本更新维护公告",
        "【维护时间】\n2026/11/5 6:00 - 2026/11/5 10:00",
    )
    assert (re_c["kind"], re_c["start"]["day"], re_c["start"]["clock"], re_c["end"]["clock"]) == (
        "version", "2026-11-05", "06:00", "10:00",
    )

    nte_c, = cn_official_candidates(
        "《异环》11月26日停服维护公告",
        "《异环》11月26日停服维护公告\n2026.11.25\n为了给各位鉴定师带来更好的游戏体验，《异环》将于\n11月26日06:00 - 11:00\n进行停服维护。",
    )
    assert (nte_c["kind"], nte_c["start"]["day"], nte_c["start"]["year_inferred"], nte_c["end"]["clock"]) == (
        "version", "2026-11-26", True, "11:00",
    )

    sched = scheduled_collections(0, 0, 0, 0, 0, 1800, 1800, 1800)
    assert set(sched) == {"wuwa-cn-archive", "re1999-cn-archive", "nte-cn-archive"}
