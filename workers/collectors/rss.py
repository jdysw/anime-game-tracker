from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit

import feedparser
import httpx
from pydantic import BaseModel


class FeedItem(BaseModel):
    external_id: str
    title: str
    url: str
    body: str


def read_feed(location: str) -> list[FeedItem]:
    if urlsplit(location).scheme in {"https", "http"}:
        response = httpx.get(location, timeout=20, follow_redirects=True)
        response.raise_for_status()
        data = response.content
    else:
        data = Path(location).read_bytes()

    feed = feedparser.parse(data, sanitize_html=False)
    if feed.bozo:
        raise ValueError(f"RSS 解析失败: {feed.bozo_exception}")

    items = []
    for entry in feed.entries:
        url = entry.get("link", "")
        if urlsplit(url).scheme not in {"https", "http"} or not urlsplit(url).hostname:
            continue
        identity = entry.get("id") or url
        items.append(FeedItem(
            external_id=sha256(identity.encode()).hexdigest(),
            title=entry.get("title", ""),
            url=url,
            body=entry.get("summary", ""),
        ))
    if len({item.external_id for item in items}) != len(items):
        raise ValueError("RSS 公告标识重复")
    return items
