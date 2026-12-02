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
