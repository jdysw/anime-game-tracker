from datetime import date
from types import SimpleNamespace

import pytest
from bs4 import BeautifulSoup

from workers.collectors.endfield import HOME_URL, article_urls, parse_article
from workers.endfield_review import endfield_candidates
from workers.tasks import scheduled_collections


def soup(html):
    return BeautifulSoup(html, "html.parser")


def test_endfield_home_only_uses_canonical_news_paths():
    home = soup("""
        <a href="/news/0042">公告</a><a href="/news/0042">重复</a>
        <a href="//other.example/news/123">站外</a><a href="/news/44?draft=1">带参数</a>
        <a href="/zh-tw/news/88">其他区域</a><a href="/news/001">第二条</a>
    """)
    assert article_urls(home) == [HOME_URL + "news/0042", HOME_URL + "news/001"]
    with pytest.raises(ValueError, match="缺少公告链接"):
        article_urls(soup('<a href="/news">列表</a>'))


def test_endfield_checks_article_identity_and_extracts_text():
    url = HOME_URL + "news/0042"
    article = soup(f"""
        <meta property="og:url" content="{url}">
        <meta property="og:title" content="版本更新 | 明日方舟：终末地">
        <div class="__20-NoticeDetail_content__dynamic"><p>维护<strong>06:00</strong></p><p>第二段</p></div>
    """)
    item = parse_article(article, url)
    assert (item.title, item.body, item.url, item.content_kind) == (
        "版本更新", "维护06:00\n第二段", url, "official_article",
    )
    with pytest.raises(ValueError, match="原始地址"):
        parse_article(article, HOME_URL + "news/42")


def test_endfield_collection_schedule_can_be_disabled_independently():
    assert list(scheduled_collections(0, 60)) == ["endfield-cn-archive"]
    assert scheduled_collections(60, 1800)["endfield-cn-archive"]["kwargs"]["collector"] == "endfield"
    with pytest.raises(ValueError):
        scheduled_collections(0, 59)


def test_image_only_endfield_article_retains_official_asset_link():
    url = HOME_URL + "news/0312"
    article = soup(f"""
        <meta property="og:url" content="{url}">
        <meta property="og:title" content="图片公告">
        <div class="__20-NoticeDetail_content__example">
          <img src="https://web.hycdn.cn/notice.png"><img src="https://outside.example/test.png">
        </div>
    """)
    item = parse_article(article, url)
    assert (item.body, item.content_kind) == ("https://web.hycdn.cn/notice.png", "official_media")


def test_endfield_exact_maintenance_and_relative_event_dates():
    exact = "■ 更新维护时间\n2026/11/25 06:00 - 2026/11/25 12:00（UTC+8）"
    item, = endfield_candidates("样例版本更新说明", exact)
    assert (item["start"]["day"], item["end"]["clock"]) == ("2026-11-25", "12:00")
    relative = "· 开放时间：版本更新后 - 2026/12/23 11:59（服务器时间）"
    pending, = endfield_candidates("样例特许寻访说明", relative)
    assert pending["start"] is None
    versions = [SimpleNamespace(id=12, title="「穿越甚大蘑境与你相逢」版本更新说明", starts_on=date(2026, 11, 25))]
    anchored, = endfield_candidates(
        "「锻砧、行囊与蜜糖」特许寻访说明",
        "· 开放时间：「穿越甚大蘑境与你相逢」版本更新后 - 2026/12/23 11:59（服务器时间）",
        versions,
    )
    assert anchored["start"]["day"] == "2026-11-25"
    assert anchored["start"]["anchored_event_id"] == 12
    assert anchored["end"]["day"] == "2026-12-23"
