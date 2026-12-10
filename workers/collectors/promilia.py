import hashlib
import html
import time
import uuid

import httpx
from bs4 import BeautifulSoup

from workers.collectors.http_client import fetch_json, fetch_text, official_http_client
from workers.collectors.items import CollectedAnnouncement

MANJUU_ANNOUNCE_BASE = "https://api-grp.manjuu.com/announce/web/announcement"
PROMILIA_SOURCE = {
    "collector": "promilia",
    "source_key": "promilia-cn",
    "source_name": "蓝色星原：旅谣国服官网",
    "game": "蓝色星原：旅谣",
    "source_url": "https://azurpromilia.manjuu.com/",
}
SKIP_TITLES = ("概率公示", "常见问题", "防沉迷", "公平运营", "封禁")


def manjuu_signed_headers(params: dict[str, str], *, now_ms: int | None = None) -> dict[str, str]:
    ts = str(int(time.time() * 1000) if now_ms is None else now_ms)
    qs = "&".join(f"{k}={v}" for k, v in sorted(params.items()))
    sign = hashlib.md5((ts + qs).encode()).hexdigest()
    return {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "sign": sign,
        "timestamp": ts,
        "lang": "zh-cn",
        "sdk-version": "1.0.0",
        "device-id": str(uuid.uuid4()),
        "grp-trace-id": str(uuid.uuid4()),
        "grp-client-info": "web",
    }


def _html_to_text(raw_html: str) -> str:
    soup = BeautifulSoup(html.unescape(raw_html or ""), "html.parser")
    for br in soup.find_all("br"):
        br.replace_with("\n")
    return "\n".join(line.strip() for line in soup.get_text("\n").splitlines() if line.strip())


def parse_promilia_detail(ann_id: str, title: str, content_url: str, raw_html: str) -> CollectedAnnouncement | None:
    clean_title = (title or "").strip()
    if not ann_id or not clean_title or any(skip in clean_title for skip in SKIP_TITLES):
        return None
    body = _html_to_text(raw_html)
    if not body:
        return None
    return CollectedAnnouncement(
        external_id=str(ann_id),
        title=clean_title,
        url=content_url or PROMILIA_SOURCE["source_url"],
        body=body,
        content_kind="official_article",
    )


async def read_promilia_news() -> list[CollectedAnnouncement]:
    items: list[CollectedAnnouncement] = []
    async with official_http_client(follow_redirects=True) as client:
        params = {"page": "1", "pageSize": "10", "type": "notice"}
        payload = await fetch_json(
            client,
            "GET",
            f"{MANJUU_ANNOUNCE_BASE}/pagelist",
            label="蛮啾公告列表接口",
            params=params,
            headers=manjuu_signed_headers(params),
        )
        if payload.get("code") != 0:
            raise ValueError(f"蛮啾公告接口返回错误: {payload.get('msg')}")
        rows = (payload.get("data") or {}).get("rows") or []
        for row in rows:
            ann_id = str(row.get("id") or "").strip()
            title = (row.get("title") or "").strip()
            if not ann_id or not title or any(skip in title for skip in SKIP_TITLES):
                continue
            d_params = {"id": ann_id}
            d_payload = await fetch_json(
                client,
                "GET",
                f"{MANJUU_ANNOUNCE_BASE}/getdetail",
                label="蛮啾公告详情接口",
                params=d_params,
                headers=manjuu_signed_headers(d_params),
            )
            detail = d_payload.get("data") or {}
            content_url = (detail.get("contentUrl") or "").strip()
            if not content_url.startswith("https://"):
                continue
            c_text = await fetch_text(client, "GET", content_url, label="蛮啾公告正文")
            parsed = parse_promilia_detail(ann_id, title, content_url, c_text)
            if parsed is not None:
                items.append(parsed)
    return items
