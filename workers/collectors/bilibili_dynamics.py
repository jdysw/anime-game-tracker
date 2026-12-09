import asyncio
import hashlib
import os
import re
import time
import urllib.parse
from datetime import datetime, timedelta, timezone

import httpx

from workers.collectors.items import CollectedAnnouncement
from workers.collectors.official_pages import ArchiveUnavailable

BILIBILI_SPI_API = "https://api.bilibili.com/x/frontend/finger/spi"
BILIBILI_NAV_API = "https://api.bilibili.com/x/web-interface/nav"
BILIBILI_DYNAMIC_API = "https://api.bilibili.com/x/polymer/web-dynamic/v1/feed/space"
TZ_SHANGHAI = timezone(timedelta(hours=8))

MIXIN_KEY_ENC_TAB = (
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
    33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40,
    61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11,
    36, 20, 34, 44, 52,
)

BILIBILI_DYNAMIC_UIDS: dict[str, int] = {
    "re1999": 1197454103,
    "nte": 3546636978489848,
    "silverpalace": 3546879304403742,
    "genshin": 401742377,
    "starrail": 1340190821,
    "zzz": 1636034895,
    "wuwa": 1955897084,
    "promilia": 3546569016085336,
    "arknights": 161775300,
    "endfield": 1265652806,
}

_GAME_NAMES = {
    "re1999": "重返未来：1999",
    "nte": "异环",
    "silverpalace": "白银之城",
    "genshin": "原神",
    "starrail": "崩坏：星穹铁道",
    "zzz": "绝区零",
    "wuwa": "鸣潮",
    "promilia": "蓝色星原：旅谣",
    "arknights": "明日方舟",
    "endfield": "明日方舟：终末地",
}

BILIBILI_DYNAMIC_SOURCES: dict[str, dict] = {
    key: {
        "collector": f"bili_dyn_{key}",
        "source_key": f"{key}-cn-bili",
        "source_name": f"B站官方动态 · {_GAME_NAMES[key]}",
        "game": _GAME_NAMES[key],
        "source_url": f"https://space.bilibili.com/{uid}/dynamic",
    }
    for key, uid in BILIBILI_DYNAMIC_UIDS.items()
}

INCLUDE_RE = re.compile(r"征集|活动|版本|研募|棋盘|概率提升|概率UP|限时|卡池|更新|维护|前瞻|汇总|情报|公测")
SUMMARY_PIC_RE = re.compile(r"前瞻|汇总|情报|一图流|版本(?:说明|更新|内容)|公测")
EXCLUDE_RE = re.compile(r"转发抽奖|抽送|周边|壁纸|表情包|音乐会|同人|创作征集|作品征集|攻略征集|封禁公示")
HASHTAG_RE = re.compile(r"#[^#\n]+#")


def sign_wbi(params: dict, img_key: str, sub_key: str, *, now: int | None = None) -> dict:
    mixin_key = "".join((img_key + sub_key)[i] for i in MIXIN_KEY_ENC_TAB)[:32]
    signed = {**params, "wts": int(time.time()) if now is None else now}
    cleaned = {
        k: "".join(ch for ch in str(v) if ch not in "!'()*")
        for k, v in sorted(signed.items())
    }
    query = urllib.parse.urlencode(cleaned)
    cleaned["w_rid"] = hashlib.md5((query + mixin_key).encode()).hexdigest()
    return cleaned


def _extract_title(opus_title: str, text: str) -> str:
    if opus_title and opus_title.strip():
        return opus_title.strip()[:120]
    for line in text.splitlines():
        cleaned = HASHTAG_RE.sub("", line).strip(" \t|｜·")
        if cleaned.startswith("【") and cleaned.endswith("】") and "】" not in cleaned[1:-1]:
            cleaned = cleaned[1:-1].strip(" \t|｜·")
        if len(cleaned) >= 4:
            return cleaned[:120]
    return text.splitlines()[0].strip()[:120] if text.strip() else ""


def _read_json(response: httpx.Response, label: str) -> dict:
    try:
        payload = response.json()
    except ValueError as exc:
        raise ArchiveUnavailable(f"{label}返回非有效 JSON") from exc
    if not isinstance(payload, dict):
        raise ArchiveUnavailable(f"{label}响应结构异常")
    return payload


def _picture_url(value):
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value.startswith(("http://", "https://", "//")):
        return None
    try:
        url = urllib.parse.urlsplit(urllib.parse.urljoin("https://i0.hdslb.com/", value))
        if (url.scheme not in {"http", "https"} or not url.hostname or not url.hostname.endswith(".hdslb.com")
                or url.username or url.password or url.port is not None
                or not re.fullmatch(r"/[^?#]+\.(?:png|jpe?g|webp)(?:@[^/]*)?", url.path, re.IGNORECASE)):
            return None
    except ValueError:
        return None
    return url._replace(scheme="https", path=url.path.split("@", 1)[0], query="", fragment="").geturl()


def parse_bilibili_dynamics(payload: dict) -> list[CollectedAnnouncement]:
    if not isinstance(payload, dict):
        raise ArchiveUnavailable("B站动态接口响应格式异常（非 JSON 对象）")
    if payload.get("code") != 0:
        msg = str(payload.get("message") or "").strip()
        raise ArchiveUnavailable(f"B站动态接口返回业务错误 code={payload.get('code')}: {msg}")
    data = payload.get("data")
    if not isinstance(data, dict) or "items" not in data or not isinstance(data.get("items"), list):
        raise ArchiveUnavailable("B站动态接口响应缺少有效的 items 列表")
    raw_items = data["items"]
    results: list[CollectedAnnouncement] = []
    for item in raw_items:
        if not isinstance(item, dict) or item.get("type") == "DYNAMIC_TYPE_FORWARD":
            continue
        dyn_id = str(item.get("id_str") or "").strip()
        if not dyn_id:
            continue
        modules = item.get("modules") or {}
        author = modules.get("module_author") or {}
        pub_ts = author.get("pub_ts")
        mod_dyn = modules.get("module_dynamic") or {}
        major = mod_dyn.get("major") or {}
        opus = major.get("opus") or {}
        opus_title = (opus.get("title") or "").strip()
        text = ((opus.get("summary") or {}).get("text") or (mod_dyn.get("desc") or {}).get("text") or "").strip()
        pictures = [*(opus.get("pics") or []), *((major.get("draw") or {}).get("items") or [])]
        pics = list(dict.fromkeys(url for p in pictures if isinstance(p, dict)
                                  if (url := _picture_url(p.get("url") or p.get("src")))))
        has_long_image = any(isinstance(p, dict) and isinstance(p.get("height"), int)
                             and isinstance(p.get("width"), int) and p["height"] >= 1200
                             and p["height"] >= 1.5 * p["width"] for p in pictures)
        combined = f"{opus_title}\n{text}".strip()
        if not (INCLUDE_RE.search(combined) or pics and (has_long_image or not combined)):
            continue
        title = _extract_title(opus_title, text) or "官方图片动态"
        if EXCLUDE_RE.search(title) or (not SUMMARY_PIC_RE.search(combined) and EXCLUDE_RE.search(combined)):
            continue
        pub_line = ""
        try:
            pub_ts_int = int(pub_ts) if pub_ts is not None else 0
        except (TypeError, ValueError):
            pub_ts_int = 0
        if pub_ts_int > 1_700_000_000:
            pub_day = datetime.fromtimestamp(pub_ts_int, TZ_SHANGHAI).strftime("%Y-%m-%d")
            pub_line = f"发布日期：{pub_day}"
        body_parts = [part for part in (pub_line, text) if part]
        content_kind = "official_article"
        if pics:
            body_parts.extend(pics)
            content_kind = "official_media"
        results.append(CollectedAnnouncement(
            external_id=f"bili-dyn-{dyn_id}",
            title=title,
            url=f"https://t.bilibili.com/{dyn_id}",
            body="\n".join(body_parts),
            content_kind=content_kind,
        ))
    return results


async def read_bilibili_dynamics(game_key: str) -> list[CollectedAnnouncement]:
    uid = BILIBILI_DYNAMIC_UIDS[game_key]
    cookie = os.getenv("TRACKER_BILIBILI_DYNAMIC_COOKIE", "").strip()
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Referer": f"https://space.bilibili.com/{uid}/dynamic",
    }
    transport = httpx.AsyncHTTPTransport(retries=2)
    async with httpx.AsyncClient(timeout=15.0, headers=headers, transport=transport, follow_redirects=True) as client:
        request_options = {}
        if cookie:
            request_options = {"headers": {"Cookie": cookie}, "follow_redirects": False}
        else:
            spi_resp = await client.get(BILIBILI_SPI_API)
            spi_resp.raise_for_status()
            spi_payload = _read_json(spi_resp, "B站 SPI 接口")
            if spi_payload.get("code") != 0 or not isinstance(spi_payload.get("data"), dict):
                raise ArchiveUnavailable(f"B站 SPI 接口返回异常 code={spi_payload.get('code')}")
            spi = spi_payload["data"]
            if spi.get("b_3"):
                client.cookies.set("buvid3", spi["b_3"], domain=".bilibili.com")
            if spi.get("b_4"):
                client.cookies.set("buvid4", spi["b_4"], domain=".bilibili.com")
            await asyncio.sleep(0.3)
        nav_resp = await client.get(BILIBILI_NAV_API, **request_options)
        nav_resp.raise_for_status()
        nav_payload = _read_json(nav_resp, "B站 WBI 导航接口")
        nav_data = nav_payload.get("data")
        wbi = nav_data.get("wbi_img") if isinstance(nav_data, dict) else None
        img_url = wbi.get("img_url") if isinstance(wbi, dict) else None
        sub_url = wbi.get("sub_url") if isinstance(wbi, dict) else None
        if not isinstance(img_url, str) or not img_url or not isinstance(sub_url, str) or not sub_url:
            raise ArchiveUnavailable("B站 WBI 签名参数缺失")
        img_key = img_url.rsplit("/", 1)[-1].split(".")[0]
        sub_key = sub_url.rsplit("/", 1)[-1].split(".")[0]
        params = sign_wbi({"host_mid": uid, "features": "itemOpusStyle"}, img_key, sub_key)
        await asyncio.sleep(0.3)
        feed_resp = await client.get(BILIBILI_DYNAMIC_API, params=params, **request_options)
        feed_resp.raise_for_status()
        return parse_bilibili_dynamics(_read_json(feed_resp, "B站动态接口"))
