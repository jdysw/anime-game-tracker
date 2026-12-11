import json
import re
from hashlib import sha256

from bs4 import BeautifulSoup

from workers.collectors.items import CollectedAnnouncement
from workers.collectors.official_pages import article_text, read_official_pages

NEWS_URL = "https://ak.hypergryph.com/news"
ARKNIGHTS_SOURCE = {
    "collector": "arknights", "source_key": "arknights-cn", "source_name": "明日方舟国服官网",
    "game": "明日方舟", "source_url": NEWS_URL,
}
ARTICLE_LIMIT = 6
ARTICLE_BODY = "div._0868052a"
FLIGHT_PUSH = "self.__next_f.push("


def page_property(soup: BeautifulSoup, name: str):
    marker = json.dumps(name) + ":"
    for script in soup.find_all("script"):
        raw = script.string or ""
        if not raw.startswith(FLIGHT_PUSH + "[1,") or not raw.endswith(")"):
            continue
        _, payload = json.loads(raw[len(FLIGHT_PUSH):-1])
        if marker not in payload:
            continue
        for line in payload.splitlines():
            _, _, document = line.partition(":")
            if not document.startswith('["$"') or marker not in document:
                continue
            component = json.loads(document)
            if len(component) == 4 and isinstance(component[3], dict) and name in component[3]:
                return component[3][name]
    raise ValueError(f"官网页面缺少 {name}，可能已改版")


def latest_ids(soup: BeautifulSoup) -> list[str]:
    rows = page_property(soup, "initialData")["LATEST"]["list"]
    if not rows:
        raise ValueError("官网公告列表为空")
    ids = list(dict.fromkeys(row["cid"] for row in rows))
    if any(not isinstance(cid, str) or not re.fullmatch(r"[0-9]+", cid) for cid in ids):
        raise ValueError("官网公告标识格式已变化")
    return ids[:ARTICLE_LIMIT]


def parse_article(soup: BeautifulSoup, cid: str) -> CollectedAnnouncement:
    data = page_property(soup, "articleData")
    if data["cid"] != cid:
        raise ValueError(f"官网返回的公告标识与请求不符: {cid}")

    article = soup.select_one(ARTICLE_BODY)
    if article is None:
        raise ValueError(f"官网公告缺少正文: {cid}")
    body = article_text(article)
    title = data["title"].strip()
    if not body or not title:
        raise ValueError(f"官网公告标题或正文为空: {cid}")
    return CollectedAnnouncement(
        external_id=sha256(cid.encode()).hexdigest(),
        title=title,
        url=f"{NEWS_URL}/{cid}",
        body=body,
        content_kind="official_article",
    )


async def read_arknights_news(*, article_url=None) -> list[CollectedAnnouncement]:
    if article_url and not re.fullmatch(re.escape(NEWS_URL) + r"/[0-9]+", article_url):
        raise ValueError("只接受国服官网公告链接")
    return await read_official_pages(
        NEWS_URL, ARKNIGHTS_SOURCE["source_name"],
        lambda soup: [article_url] if article_url else [f"{NEWS_URL}/{cid}" for cid in latest_ids(soup)],
        lambda soup, url: parse_article(soup, url.rsplit("/", 1)[-1]), ARTICLE_LIMIT,
    )
