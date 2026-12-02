import html

import httpx
from bs4 import BeautifulSoup

from workers.collectors.items import CollectedAnnouncement

RE1999_API = "https://re.bluepoch.com/activity/official/websites/information/query"
RE1999_SOURCE = {
    "collector": "re1999",
    "source_key": "re1999-cn",
    "source_name": "重返未来：1999国服官网",
    "game": "重返未来：1999",
    "source_url": "https://re.bluepoch.com/home/index.html",
}
MAX_ITEMS = 12


def _html_to_text(raw_html: str) -> str:
    soup = BeautifulSoup(html.unescape(raw_html or ""), "html.parser")
    for br in soup.find_all("br"):
        br.replace_with("\n")
    return "\n".join(line.strip() for line in soup.get_text("\n").splitlines() if line.strip())


def parse_re1999_payload(payload: dict) -> list[CollectedAnnouncement]:
    if payload.get("code") != 200:
        raise ValueError("重返未来：1999 官网接口返回错误")
    items: list[CollectedAnnouncement] = []
    for entry in (payload.get("data") or {}).get("pageData") or []:
        news_id = entry.get("id")
        title = (entry.get("title") or "").strip()
        raw_content = entry.get("content") or ""
        if not news_id or not title:
            continue
        body = _html_to_text(raw_content)
        if not body:
            continue
        items.append(CollectedAnnouncement(
            external_id=str(news_id),
            title=title,
            url=f"https://re.bluepoch.com/home/detail.html#newsId?{news_id}",
            body=body,
            content_kind="official_article",
        ))
        if len(items) >= MAX_ITEMS:
            break
    return items


async def read_re1999_news() -> list[CollectedAnnouncement]:
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(
            RE1999_API,
            json={"current": 1, "pageSize": MAX_ITEMS, "gameId": 50001},
        )
        resp.raise_for_status()
    return parse_re1999_payload(resp.json())
