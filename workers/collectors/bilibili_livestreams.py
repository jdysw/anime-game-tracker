import asyncio
import re
from datetime import datetime, timedelta, timezone

import httpx

from workers.collectors.items import CollectedAnnouncement
from workers.collectors.official_pages import ArchiveUnavailable

BILIBILI_RESERVATION_API = "https://api.bilibili.com/x/space/reservation"
BILIBILI_LIVESTREAM_SOURCE = {
    "collector": "bilibili_livestreams",
    "source_key": "bilibili-cn-livestreams",
    "source_name": "B站官方直播预约",
    "game": "前瞻直播",
    "source_url": "https://live.bilibili.com/",
}
TZ_SHANGHAI = timezone(timedelta(hours=8))

# Verified official mainland China game accounts on Bilibili.
OFFICIAL_BILIBILI_ACCOUNTS: tuple[tuple[str, int], ...] = (
    ("原神", 401742377),
    ("崩坏：星穹铁道", 1340190821),
    ("绝区零", 1636034895),
    ("明日方舟", 161775300),
    ("明日方舟：终末地", 1265652806),
    ("鸣潮", 1955897084),
    ("重返未来：1999", 1197454103),
    ("异环", 3546636978489848),
    ("白银之城", 3546879304403742),
    ("蓝色星原：旅谣", 3546569016085336),
    ("无限大", 3494379073309365),
)
PREFIX = re.compile(r"^直播预约[：:]\s*")


def parse_bilibili_reservations(game: str, uid: int, payload: dict) -> list[CollectedAnnouncement]:
    if not isinstance(payload, dict):
        raise ArchiveUnavailable("B站直播预约接口响应格式异常")
    if payload.get("code") != 0:
        msg = str(payload.get("message") or "").strip()
        raise ArchiveUnavailable(f"B站直播预约接口返回业务错误 code={payload.get('code')}: {msg}")
    raw_data = payload.get("data")
    if raw_data is None:
        return []
    if not isinstance(raw_data, list):
        raise ArchiveUnavailable("B站直播预约接口 data 字段结构异常")
    entries = raw_data
    items: list[CollectedAnnouncement] = []
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("type") != 2:
            continue
        sid = entry.get("sid")
        raw_name = (entry.get("name") or "").strip()
        start_ts = entry.get("live_plan_start_time") or entry.get("etime")
        if not sid or not raw_name or not isinstance(start_ts, int) or start_ts < 1_700_000_000:
            continue
        title = PREFIX.sub("", raw_name).strip() or raw_name
        dt = datetime.fromtimestamp(start_ts, TZ_SHANGHAI)
        time_str = dt.strftime("%Y-%m-%d %H:%M")
        space_url = f"https://space.bilibili.com/{uid}"
        body = "\n".join([
            f"游戏：{game}",
            f"直播标题：{title}",
            f"开播时间：{time_str}（北京时间）",
            f"来源：B站官方空间 {space_url}",
        ])
        items.append(CollectedAnnouncement(
            external_id=f"{uid}-{sid}",
            title=title,
            url=space_url,
            body=body,
            content_kind="official_article",
        ))
    return items


async def read_bilibili_livestreams() -> list[CollectedAnnouncement]:
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": "https://space.bilibili.com/",
    }
    transport = httpx.AsyncHTTPTransport(retries=2)
    items: list[CollectedAnnouncement] = []
    succeeded = 0
    last_error: Exception | None = None
    async with httpx.AsyncClient(timeout=15.0, headers=headers, transport=transport) as client:
        for index, (game, uid) in enumerate(OFFICIAL_BILIBILI_ACCOUNTS):
            if index > 0:
                await asyncio.sleep(0.25)
            try:
                resp = await client.get(BILIBILI_RESERVATION_API, params={"vmid": uid})
                resp.raise_for_status()
                try:
                    payload = resp.json()
                except ValueError as exc:
                    raise ArchiveUnavailable("B站直播预约接口返回非有效 JSON") from exc
                items.extend(parse_bilibili_reservations(game, uid, payload))
                succeeded += 1
            except Exception as exc:
                last_error = exc
                continue
    if succeeded == 0 and last_error is not None:
        if isinstance(last_error, (ArchiveUnavailable, httpx.TransportError, httpx.HTTPStatusError)):
            raise last_error
        raise ArchiveUnavailable("B站官方直播预约全部账号采集失败") from last_error
    return items
