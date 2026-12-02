from datetime import date
from types import SimpleNamespace

from workers.collectors.genshin import normalize_ann_html, parse_genshin_announcements
from workers.genshin_review import genshin_candidates
from workers.tasks import scheduled_collections


def test_genshin_html_normalization_and_filtering():
    raw = '<p>〓祈愿时间〓</p><p>&lt;t class="t_lc"&gt;2026/11/24 18:00&lt;/t&gt;</p><p>~</p><p>&lt;t class="t_lc"&gt;2026/12/15 14:59&lt;/t&gt;</p>'
    assert "2026/11/24 18:00 ~ 2026/12/15 14:59" in normalize_ann_html(raw)

    list_payload = {
        "retcode": 0,
        "data": {
            "list": [
                {
                    "type_id": 1,
                    "list": [
                        {"ann_id": 21979, "title": "「厉影定格录」活动：留影挑战"},
                        {"ann_id": 21849, "title": "游戏调研"},
                    ],
                },
                {
                    "type_id": 2,
                    "list": [
                        {"ann_id": 22015, "title": "「坏灭肇始之时」7.2版本更新说明"},
                        {"ann_id": 22031, "title": "游戏更新修复与优化说明"},
                    ],
                },
            ],
        },
    }
    content_payload = {
        "retcode": 0,
        "data": {
            "list": [
                {"ann_id": 21979, "content": "<p>〓活动时间〓</p><p>2026/11/27 10:00 ~ 2026/12/07 03:59</p>"},
                {"ann_id": 22015, "content": "<p>〓更新时间〓</p><p>2026/11/04 06:00开始，预计5个小时完成。</p>"},
            ],
        },
    }
    items = parse_genshin_announcements(list_payload, content_payload)
    assert [item.external_id for item in items] == ["21979", "22015"]


def test_genshin_exact_and_version_anchored_candidates():
    exact, = genshin_candidates(
        "「厉影定格录」活动：留影挑战",
        "〓活动时间〓\n2026/11/27 10:00 ~ 2026/12/07 03:59",
    )
    assert (exact["start"]["day"], exact["start"]["clock"], exact["end"]["day"]) == (
        "2026-11-27", "10:00", "2026-12-07",
    )

    versions = [SimpleNamespace(id=30, title="「坏灭肇始之时」7.2版本更新说明", starts_on=date(2026, 11, 4))]
    anchored, = genshin_candidates(
        "「神铸赋形」祈愿",
        "〓祈愿时间〓\n7.2版本更新后 ~ 2026/11/24 17:59",
        versions,
    )
    assert anchored["start"]["day"] == "2026-11-04"
    assert anchored["start"]["anchored_event_id"] == 30
    assert anchored["end"]["day"] == "2026-11-24"
    assert "genshin-cn-archive" in scheduled_collections(0, 0, 0, 0, 1800)
