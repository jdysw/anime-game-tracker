import asyncio
import hashlib
import os
import re
import time
import urllib.parse
from datetime import datetime, timedelta, timezone

import httpx

from apps.api.game_registry import BILIBILI_GAMES

from workers.collectors.http_client import official_http_client, read_json_payload, request_with_retry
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
    slug: spec.bilibili[0] for slug, spec in BILIBILI_GAMES.items()
}

BILIBILI_DYNAMIC_SOURCES: dict[str, dict] = {
    key: {
        "collector": f"bili_dyn_{key}",
        "source_key": f"{key}-cn-bili",
        "source_name": f"B站官方动态 · {BILIBILI_GAMES[key].name}",
        "game": BILIBILI_GAMES[key].name,
        "source_url": f"https://space.bilibili.com/{uid}/dynamic",
    }
    for key, uid in BILIBILI_DYNAMIC_UIDS.items()
}

INCLUDE_RE = re.compile(r"征集|活动|版本|研募|棋盘|概率提升|概率UP|限时|卡池|更新|维护|前瞻|汇总|情报|公测")
SUMMARY_PIC_RE = re.compile(r"前瞻|汇总|情报|一图流|版本(?:说明|更新|内容)|公测")
EXCLUDE_RE = re.compile(
    r"转发抽奖|互动抽奖|抽送|周边|壁纸|表情包|音乐会|音乐专辑|原声音乐|上架音乐平台"
    r"|盲盒|交通卡|同人|创作征集|作品征集|攻略征集|创作激励|封禁公示"
    r"|角色档案|学员档案|奇波图鉴|角色前瞻|角色PV|幕后创作|活动奖励家具|新增服饰|赠送头像|定制头像"
    r"|延迟开服|动画区特别活动|百屏共贺|箱外回音"
)
FOOTER_SEP_RE = re.compile(r"(?m)^\s*(?:[—\-_=]{6,})\s*$")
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
        main_text = FOOTER_SEP_RE.split(text, maxsplit=1)[0].strip() if text else ""
        main_combined = f"{opus_title}\n{main_text}".strip()
        if not (INCLUDE_RE.search(main_combined) or (pics and (has_long_image or not main_combined))):
            continue
        title = _extract_title(opus_title, text) or "官方图片动态"
        if EXCLUDE_RE.search(title) or (not SUMMARY_PIC_RE.search(main_combined) and EXCLUDE_RE.search(main_combined)):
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
        "Referer": f"https://space.bilibili.com/{uid}/dynamic",
    }
    async with official_http_client(timeout=15.0, headers=headers, follow_redirects=True) as client:
        request_options = {}
        if cookie:
            request_options = {"headers": {"Cookie": cookie}, "follow_redirects": False}
        else:
            spi_resp = await request_with_retry(client, "GET", BILIBILI_SPI_API, label="B站 SPI 接口")
            spi_payload = read_json_payload(spi_resp, "B站 SPI 接口")
            if spi_payload.get("code") != 0 or not isinstance(spi_payload.get("data"), dict):
                raise ArchiveUnavailable(f"B站 SPI 接口返回异常 code={spi_payload.get('code')}")
            spi = spi_payload["data"]
            if spi.get("b_3"):
                client.cookies.set("buvid3", spi["b_3"], domain=".bilibili.com")
            if spi.get("b_4"):
                client.cookies.set("buvid4", spi["b_4"], domain=".bilibili.com")
            await asyncio.sleep(0.3)
        nav_resp = await request_with_retry(
            client, "GET", BILIBILI_NAV_API, label="B站 WBI 导航接口", **request_options,
        )
        nav_payload = read_json_payload(nav_resp, "B站 WBI 导航接口")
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
        feed_resp = await request_with_retry(
            client, "GET", BILIBILI_DYNAMIC_API, label="B站动态接口", params=params, **request_options,
        )
        return parse_bilibili_dynamics(read_json_payload(feed_resp, "B站动态接口"))
