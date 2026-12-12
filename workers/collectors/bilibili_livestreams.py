import asyncio
import logging
import re
from datetime import datetime, timedelta, timezone

import httpx
from workers.collectors.http_client import fetch_json, official_http_client

from workers.collectors.items import CollectedAnnouncement, CollectionResult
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
    if "data" not in payload:
        raise ArchiveUnavailable("B站直播预约缺少 data 字段")
    raw_data = payload["data"]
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


async def read_bilibili_livestreams() -> CollectionResult:
    headers = {"Referer": "https://space.bilibili.com/"}
    result = CollectionResult()
    pending = list(OFFICIAL_BILIBILI_ACCOUNTS)
    last_error = None
    async with official_http_client(timeout=15.0, headers=headers) as client:
        for attempt in range(2):
            failed = []
            for index, (game, uid) in enumerate(pending):
                if index or attempt:
                    await asyncio.sleep(1 if attempt else 0.25)
                try:
                    payload = await fetch_json(client, "GET", BILIBILI_RESERVATION_API,
                                               params={"vmid": uid}, retries=0, label="B站直播预约接口")
                    items = parse_bilibili_reservations(game, uid, payload)
                    entries = payload.get("data") or []
                    if any(not isinstance(row, dict) or "type" not in row for row in entries):
                        raise ArchiveUnavailable("B站预约条目格式异常")
                    if len(items) != sum(row["type"] == 2 for row in entries):
                        raise ArchiveUnavailable("B站直播预约条目不完整")
                except (ArchiveUnavailable, httpx.HTTPError, ValueError, TypeError, AttributeError,
                        OverflowError, OSError) as exc:
                    last_error = exc
                    result.components[str(uid)] = "failed"
                    logging.getLogger(__name__).warning("reservation uid=%s failure=%s", uid, type(exc).__name__)
                    if not isinstance(exc, httpx.HTTPStatusError) or exc.response.status_code >= 500 or exc.response.status_code in (408, 429):
                        failed.append((game, uid))
                    continue
                result.components[str(uid)] = "ok"
                result.items.extend(items)
                result.fetched += len(entries)
            if not failed or "ok" not in result.components.values():
                break
            pending = failed
    if "ok" not in result.components.values():
        if isinstance(last_error, (ArchiveUnavailable, httpx.HTTPError)):
            raise last_error
        raise ArchiveUnavailable("B站官方直播预约全部账号采集失败") from last_error
    return result
