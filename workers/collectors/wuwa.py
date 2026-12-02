import html

import httpx
from bs4 import BeautifulSoup

from workers.collectors.items import CollectedAnnouncement

WUWA_JSON_BASE = "https://media-cdn-mingchao.kurogame.com/akiwebsite/website2.0/json/G152/zh"
WUWA_SOURCE = {
    "collector": "wuwa",
    "source_key": "wuwa-cn",
    "source_name": "鸣潮国服官网",
    "game": "鸣潮",
    "source_url": "https://mc.kurogames.com/main/news",
}
MAX_ITEMS = 12


def _html_to_text(raw_html: str) -> str:
    soup = BeautifulSoup(html.unescape(raw_html or ""), "html.parser")
    for br in soup.find_all("br"):
        br.replace_with("\n")
    return "\n".join(line.strip() for line in soup.get_text("\n").splitlines() if line.strip())


def _extract_images(raw_html: str) -> list[str]:
    soup = BeautifulSoup(html.unescape(raw_html or ""), "html.parser")
    urls = []
    for img in soup.find_all("img"):
        src = (img.get("src") or "").strip()
        if src.startswith("https://") and src not in urls:
            urls.append(src)
    return urls


def parse_wuwa_article(payload: dict) -> CollectedAnnouncement | None:
    article_id = payload.get("articleId")
    title = (payload.get("articleTitle") or "").strip()
    raw_content = payload.get("articleContent") or ""
    if not article_id or not title:
        return None
    body = _html_to_text(raw_content)
    content_kind = "official_article"
    if not body:
        images = _extract_images(raw_content)
        if not images:
            return None
        body = "\n".join(images)
        content_kind = "official_media"
    return CollectedAnnouncement(
        external_id=str(article_id),
        title=title,
        url=f"https://mc.kurogames.com/main/news/detail/{article_id}",
        body=body,
        content_kind=content_kind,
    )


async def read_wuwa_news() -> list[CollectedAnnouncement]:
    transport = httpx.AsyncHTTPTransport(retries=3)
    async with httpx.AsyncClient(timeout=20.0, transport=transport) as client:
        menu_resp = await client.get(f"{WUWA_JSON_BASE}/MainMenu.json")
        menu_resp.raise_for_status()
        menu = menu_resp.json()
        raw_articles = menu.get("article", []) if isinstance(menu, dict) else menu
        seen: set[int] = set()
        ids: list[int] = []
        for entry in raw_articles:
            aid = entry.get("articleId")
            if aid and int(aid) not in seen:
                seen.add(int(aid))
                ids.append(int(aid))
            if len(ids) >= MAX_ITEMS:
                break
        items: list[CollectedAnnouncement] = []
        for aid in ids:
            art_resp = await client.get(f"{WUWA_JSON_BASE}/article/{aid}.json")
            art_resp.raise_for_status()
            parsed = parse_wuwa_article(art_resp.json())
            if parsed is not None:
                items.append(parsed)
    return items
