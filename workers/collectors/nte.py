import json
import re
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from workers.collectors.items import CollectedAnnouncement

NTE_BASE = "https://yh.wanmei.com"
NTE_NEWS_JS = "https://yh.wanmei.com/include/newsData20260112.js"
NTE_SOURCE = {
    "collector": "nte",
    "source_key": "nte-cn",
    "source_name": "异环国服官网",
    "game": "异环",
    "source_url": "https://yh.wanmei.com/news/index.html",
}
MAX_ITEMS = 12
ID_FROM_URL = re.compile(r"/(\d+)\.html$")


def parse_nte_index(js_text: str) -> list[dict]:
    match = re.search(r"var\s+newsdataObj\s*=\s*(\{[\s\S]*\})\s*;?\s*$", js_text.strip())
    if not match:
        raise ValueError("异环官网新闻索引格式无效")
    cleaned = re.sub(r",(\s*[\]}])", r"\1", match.group(1))
    data = json.loads(cleaned)
    entries = data.get("pc", {}).get("news", [])
    seen: set[str] = set()
    result: list[dict] = []
    for entry in entries:
        rel_url = (entry.get("url") or "").strip()
        title = (entry.get("title") or "").strip()
        id_match = ID_FROM_URL.search(rel_url)
        if not id_match or not title:
            continue
        ext_id = id_match.group(1)
        if ext_id in seen:
            continue
        seen.add(ext_id)
        result.append({
            "external_id": ext_id,
            "title": title,
            "url": urljoin(NTE_BASE, rel_url),
            "time": (entry.get("time") or "").strip(),
        })
        if len(result) >= MAX_ITEMS:
            break
    return result


def parse_nte_article(html_text: str, *, external_id: str, title: str, url: str, pub_time: str = "") -> CollectedAnnouncement | None:
    soup = BeautifulSoup(html_text, "html.parser")
    for tag in soup(["script", "style", "nav", "header", "footer"]):
        tag.decompose()
    lines = [line.strip() for line in soup.get_text("\n").splitlines() if line.strip()]
    # Trim leading navigation chrome before the article title if present.
    for idx, line in enumerate(lines):
        if line == title:
            lines = lines[idx:]
            break
    if pub_time and not any(pub_time in line or pub_time.replace("-", ".") in line for line in lines[:5]):
        lines.insert(0, pub_time)
    body = "\n".join(lines).strip()
    if not body:
        return None
    return CollectedAnnouncement(
        external_id=external_id,
        title=title,
        url=url,
        body=body,
        content_kind="official_article",
    )


async def read_nte_news() -> list[CollectedAnnouncement]:
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    async with httpx.AsyncClient(timeout=20.0, follow_redirects=True, headers=headers) as client:
        idx_resp = await client.get(NTE_NEWS_JS)
        idx_resp.raise_for_status()
        entries = parse_nte_index(idx_resp.text)
        items: list[CollectedAnnouncement] = []
        for entry in entries:
            art_resp = await client.get(entry["url"])
            art_resp.raise_for_status()
            parsed = parse_nte_article(
                art_resp.text,
                external_id=entry["external_id"],
                title=entry["title"],
                url=entry["url"],
                pub_time=entry["time"],
            )
            if parsed is not None:
                items.append(parsed)
    return items
