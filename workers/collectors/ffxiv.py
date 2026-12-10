import asyncio
import re
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

from apps.api.calendar_visibility import is_ffxiv_creator_activity
from workers.collectors.http_client import fetch_json, official_http_client
from workers.collectors.items import CollectedAnnouncement

NEWS_PAGE = "https://ff.web.sdo.com/web8/index.html"
NEWS_API = "https://cqnews.web.sdo.com/api/news/"
NEWS_CATEGORIES = "5309,5310,5311,5312,5313,8324,8325,8326,8327"
FFXIV_SOURCE = {
    "collector": "ffxiv",
    "source_key": "ffxiv-cn",
    "source_name": "最终幻想14国服官网",
    "game": "最终幻想14",
    "source_url": NEWS_PAGE + "#/newstab/newslist",
}

LIVE_TITLE = re.compile(r"直播|转播|制作人来信|前瞻|LIVE", re.I)
VERSION_TITLE = re.compile(r"全区全服更新维护|(?:\d+\.\d+\s*版本).*(?:更新|上线|开放|实装|专题站|情报公开)")
ACTIVITY_TITLE = re.compile(r"活动|限时(?:开启|开放|挑战)|联动复刻|莫古莫古.*大收集")


def announcement_kind(title: str) -> str | None:
    if is_ffxiv_creator_activity(title):
        return None
    if re.search(r"回顾|回放|录播|重播|录像|切片|中奖|文字版|现已结束|维护完成|更新笔记|已知问题|售罄", title):
        return None
    if re.search(r"道具商城|周边|预售|上架|优惠券|典藏包|商城折扣", title):
        return None
    if LIVE_TITLE.search(title):
        return "livestream"
    if VERSION_TITLE.search(title):
        return "version"
    if ACTIVITY_TITLE.search(title):
        return "activity"
    return None


def parse_article(article: dict) -> CollectedAnnouncement:
    external_id = str(article["Id"])
    html = (article.get("Content") or "").replace("\u200b", "")
    soup = BeautifulSoup(re.sub(r"[\r\n\t]+", " ", html), "html.parser")
    for node in soup(["script", "style"]):
        node.decompose()
    for row in soup.find_all("tr"):
        cells = [cell.get_text().strip() for cell in row.find_all(["td", "th"], recursive=False)]
        cells = [cell for cell in cells if cell]
        if cells:
            row.clear()
            row.append(" | ".join([" ".join(cells[:2]), *cells[2:]]))
    for node in soup(["p", "div", "li", "h2", "h3", "tr", "br"]):
        node.append("\n")
    lines = [" ".join(line.split()) for line in soup.get_text().splitlines() if line.strip()]
    if published := article.get("PublishDate"):
        lines.insert(0, f"发布日期：{published}")
    for link in soup.find_all("a", href=True):
        href = link["href"].strip()
        if urlparse(href).hostname == "live.bilibili.com" and href.startswith("https://"):
            line = f"直播链接：{href}"
            if line not in lines:
                lines.append(line)
    return CollectedAnnouncement(
        external_id=external_id,
        title=article["Title"].strip(),
        url=NEWS_PAGE + f"#/newstab/newscont/{external_id}",
        body="\n".join(lines),
        content_kind="official_article",
    )


async def _news_data(client, endpoint, **params):
    payload = await fetch_json(
        client,
        "GET",
        NEWS_API + endpoint,
        label=f"最终幻想14官网接口（{endpoint}）",
        params={"gameCode": "ff", **params},
    )
    if str(payload.get("Code")) != "0":
        raise ValueError(f"最终幻想14官网 API 返回错误：{endpoint}")
    return payload["Data"]


async def read_ffxiv_news() -> list[CollectedAnnouncement]:
    async with official_http_client(timeout=15.0) as client:
        entries = {}
        for page in range(2):
            rows = await _news_data(client, "newsList", CategoryCode=NEWS_CATEGORIES, pageIndex=page, pageSize=50)
            if not isinstance(rows, list):
                raise ValueError("最终幻想14官网新闻列表格式无效")
            for row in rows:
                if isinstance(row.get("Id"), int) and announcement_kind(row.get("Title") or ""):
                    entries.setdefault(row["Id"], row)
        semaphore = asyncio.Semaphore(4)

        async def fetch(article_id):
            async with semaphore:
                detail = await _news_data(client, "newsDetail", id=article_id)
            if detail.get("Id") != article_id:
                raise ValueError("最终幻想14官网正文 ID 与列表不符")
            return parse_article(detail)

        ordered = sorted(entries, key=lambda item: (entries[item].get("PublishDate") or "", item))
        return await asyncio.gather(*(fetch(article_id) for article_id in ordered))
