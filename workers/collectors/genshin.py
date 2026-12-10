import html
import re

import httpx
from bs4 import BeautifulSoup

from workers.collectors.http_client import fetch_json, official_http_client
from workers.collectors.items import CollectedAnnouncement

ANN_API_BASE = "https://hk4e-ann-api.mihoyo.com/common/hk4e_cn/announcement/api"
ANN_PARAMS = {
    "game": "hk4e",
    "game_biz": "hk4e_cn",
    "lang": "zh-cn",
    "bundle_id": "hk4e_cn",
    "level": "60",
    "platform": "pc",
    "region": "cn_gf01",
    "uid": "100000000",
}
GENSHIN_SOURCE = {
    "collector": "genshin",
    "source_key": "genshin-cn",
    "source_name": "原神国服游戏内公告",
    "game": "原神",
    "source_url": "https://ys.mihoyo.com/main/news",
}
MAX_ITEMS = 25
SKIP_TITLE_MARKERS = ("游戏调研", "修复与优化说明", "每日签到", "全新内容一览", "防沉迷", "公平运营")
TIME_SPLIT = re.compile(r"\n\s*([~～\-—至])\s*\n")


def normalize_ann_html(raw_html: str) -> str:
    unescaped = html.unescape(raw_html or "")
    soup = BeautifulSoup(unescaped, "html.parser")
    for br in soup.find_all("br"):
        br.replace_with("\n")
    lines = [line.strip() for line in soup.get_text("\n").splitlines() if line.strip()]
    joined = "\n".join(lines)
    return TIME_SPLIT.sub(r" \1 ", joined)


def parse_genshin_announcements(list_payload: dict, content_payload: dict) -> list[CollectedAnnouncement]:
    if list_payload.get("retcode") != 0 or content_payload.get("retcode") != 0:
        raise ValueError("原神游戏内公告接口返回错误")
    contents = {
        int(entry["ann_id"]): entry
        for entry in content_payload.get("data", {}).get("list", [])
        if entry.get("ann_id") is not None
    }
    items: list[CollectedAnnouncement] = []
    seen: set[int] = set()
    for group in list_payload.get("data", {}).get("list", []):
        type_id = group.get("type_id")
        if type_id not in (1, 2):
            continue
        for entry in group.get("list", []):
            ann_id = int(entry["ann_id"])
            if ann_id in seen:
                continue
            title = (entry.get("title") or "").strip()
            if not title or any(marker in title for marker in SKIP_TITLE_MARKERS):
                continue
            if type_id == 2 and "版本更新说明" not in title:
                continue
            detail = contents.get(ann_id)
            if not detail:
                continue
            body = normalize_ann_html(detail.get("content", ""))
            if not body:
                continue
            seen.add(ann_id)
            items.append(CollectedAnnouncement(
                external_id=str(ann_id),
                title=title,
                url=f"{GENSHIN_SOURCE['source_url']}#ann-{ann_id}",
                body=body,
                content_kind="official_article",
            ))
            if len(items) >= MAX_ITEMS:
                return items
    return items


async def read_genshin_news() -> list[CollectedAnnouncement]:
    async with official_http_client() as client:
        list_payload = await fetch_json(
            client, "GET", f"{ANN_API_BASE}/getAnnList", label="原神公告列表", params=ANN_PARAMS,
        )
        content_payload = await fetch_json(
            client, "GET", f"{ANN_API_BASE}/getAnnContent", label="原神公告正文", params=ANN_PARAMS,
        )
    return parse_genshin_announcements(list_payload, content_payload)
