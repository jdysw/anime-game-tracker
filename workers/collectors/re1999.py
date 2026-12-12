import html
import json
import re
from datetime import datetime, timedelta, timezone

import httpx
from bs4 import BeautifulSoup

from workers.collectors.http_client import fetch_json, official_http_client, request_with_retry
from workers.collectors.items import CollectedAnnouncement, CollectionResult

RE1999_API = "https://re.bluepoch.com/activity/official/websites/information/query"
XIAOMI_RE1999_URL = "https://game.xiaomi.com/game/62346241"
TZ_SHANGHAI = timezone(timedelta(hours=8))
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


def _decode_json_str(raw: str) -> str:
    try:
        return json.loads(f'"{raw}"')
    except json.JSONDecodeError:
        return raw.replace("\\n", "\n")


def parse_xiaomi_re1999_html(raw_html: str) -> list[CollectedAnnouncement]:
    marker = '"official":{"viewpoints":{"infos":['
    start = raw_html.find(marker)
    if start < 0:
        return []
    raw = raw_html[start:]
    marks = [m.start() for m in re.finditer(r'\{"viewpointId":"', raw)]
    items: list[CollectedAnnouncement] = []
    for idx, pos in enumerate(marks):
        seg = raw[pos:marks[idx + 1] if idx + 1 < len(marks) else pos + 12000]
        vid_m = re.search(r'"viewpointId":"([^"]+)"', seg)
        title_m = re.search(r'"title":"((?:\\.|[^"\\])*)"', seg)
        if not vid_m or not title_m:
            continue
        vid = vid_m.group(1).strip()
        title = _decode_json_str(title_m.group(1)).strip()
        if not title or not any(k in title for k in ("征集", "活动", "版本")):
            continue
        parts = re.findall(r'"contentType":1,"positionIndex":\d+,"content":"((?:\\.|[^"\\])*)"', seg)
        if not parts:
            continue
        lines = []
        pub_m = re.search(r'"createTime":(\d{13})', seg)
        if pub_m:
            pub_day = datetime.fromtimestamp(int(pub_m.group(1)) / 1000, TZ_SHANGHAI).strftime("%Y-%m-%d")
            lines.append(f"发布日期：{pub_day}")
        for part in parts:
            decoded = _decode_json_str(part).strip()
            if decoded:
                lines.append(decoded)
        body = "\n".join(lines).strip()
        if not body:
            continue
        items.append(CollectedAnnouncement(
            external_id=f"xiaomi-{vid}",
            title=title,
            url=XIAOMI_RE1999_URL,
            body=body,
            content_kind="official_article",
        ))
    return items


async def read_re1999_news() -> CollectionResult:
    async with official_http_client(follow_redirects=True) as client:
        payload = await fetch_json(
            client,
            "POST",
            RE1999_API,
            label="重返未来：1999官网公告接口",
            json={"current": 1, "pageSize": MAX_ITEMS, "gameId": 50001},
        )
        items = parse_re1999_payload(payload)
        states = {"official": "ok" if items else "nomatch", "xiaomi": "failed"}
        try:
            xm_resp = await request_with_retry(
                client,
                "GET",
                XIAOMI_RE1999_URL,
                label="小米游戏重返未来：1999公告页",
                retries=1,
                raise_for_status=False,
                headers={"Referer": "https://game.xiaomi.com/"},
            )
            if xm_resp.status_code == 200:
                extra = parse_xiaomi_re1999_html(xm_resp.text)
                states["xiaomi"] = "ok" if extra else "nomatch"
                items.extend(extra)
        except (httpx.HTTPError, ValueError, AttributeError, TypeError):
            states["xiaomi"] = "failed"
    return CollectionResult(items, states, len(items))
