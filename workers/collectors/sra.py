from datetime import datetime
from hashlib import sha256

import httpx

from workers.collectors.items import CollectedAnnouncement
from workers.collectors.official_pages import ArchiveUnavailable

SRA_API_BASE = "https://starrailassistant.top/api/v1/activity"
SRA_DOC_URL = "https://starrailassistant.top/reference/public-api/"

# Games enabled for SRA public activity API ingestion.
# Add entries here to onboard additional games (e.g. ba-cn, infinitynikki, gf2, pgr, bh3).
SRA_SOURCES: dict[str, dict] = {
    "nte": {
        "collector": "sra_nte",
        "source_key": "sra-nte-cn",
        "source_name": "SRA 活动日历 · 异环",
        "game": "异环",
        "source_url": f"{SRA_API_BASE}/nte.json",
    },
}


def _fmt_iso(raw: str | None) -> str | None:
    if not raw or not isinstance(raw, str):
        return None
    text = raw.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt.strftime("%Y-%m-%d %H:%M")


def parse_sra_payload(game_id: str, payload: dict) -> list[CollectedAnnouncement]:
    if not isinstance(payload, dict) or not any(k in payload for k in ("version", "pools", "activities")):
        raise ArchiveUnavailable(f"SRA 活动接口({game_id})响应结构异常")
    url = f"{SRA_API_BASE}/{game_id}.json"
    items: list[CollectedAnnouncement] = []

    # 1. Version window
    ver = str(payload.get("version") or "").strip()
    ver_name = str(payload.get("versionName") or "").strip()
    v_start = _fmt_iso(payload.get("startTime"))
    v_end = _fmt_iso(payload.get("endTime"))
    if ver and v_start and v_end:
        v_title = f"{ver}版本「{ver_name}」版本更新" if ver_name else f"{ver}版本更新"
        v_body = "\n".join([
            f"版本时间：{v_start} ~ {v_end}",
            f"版本：{ver} {ver_name}".strip(),
            f"来源：SRA 公共活动 API ({SRA_DOC_URL})",
        ])
        items.append(CollectedAnnouncement(
            external_id=f"sra-{game_id}-version-{sha256(ver.encode()).hexdigest()[:12]}",
            title=v_title,
            url=url,
            body=v_body,
            content_kind="official_article",
        ))

    # 2. Pools (banners)
    for pool in payload.get("pools") or []:
        if not isinstance(pool, dict):
            continue
        p_name = str(pool.get("name") or "").strip()
        p_type = str(pool.get("type") or "限定卡池").strip()
        p_start = _fmt_iso(pool.get("startTime"))
        p_end = _fmt_iso(pool.get("endTime"))
        if not p_name or not p_start or not p_end:
            continue
        ups = [str(ch).strip() for ch in (pool.get("upCharacters") or []) if str(ch).strip()]
        p_title = f"「{p_name}」{p_type} · {' / '.join(ups)}" if ups else f"「{p_name}」{p_type}"
        lines = [
            f"卡池时间：{p_start} ~ {p_end}",
            f"卡池类型：{p_type}",
        ]
        if ups:
            lines.append(f"UP角色：{' / '.join(ups)}")
        key_src = f"{p_name}|{p_start[:10]}|{p_end[:10]}"
        items.append(CollectedAnnouncement(
            external_id=f"sra-{game_id}-pool-{sha256(key_src.encode()).hexdigest()[:12]}",
            title=p_title,
            url=url,
            body="\n".join(lines),
            content_kind="official_article",
        ))

    # 3. Activities
    for act in payload.get("activities") or []:
        if not isinstance(act, dict):
            continue
        a_name = str(act.get("name") or "").strip()
        a_start = _fmt_iso(act.get("startTime"))
        a_end = _fmt_iso(act.get("endTime"))
        if not a_name or not a_start or not a_end:
            continue
        a_kind = str(act.get("kind") or "").strip()
        a_desc = str(act.get("description") or "").strip()
        a_title = f"「{a_name}」活动" if "活动" not in a_name and "唤取" not in a_name and "寻访" not in a_name else a_name
        lines = [f"活动时间：{a_start} ~ {a_end}"]
        if a_kind:
            lines.append(f"活动分类：{a_kind}")
        if a_desc:
            lines.append(a_desc)
        key_src = f"{a_name}|{a_start[:10]}|{a_end[:10]}"
        items.append(CollectedAnnouncement(
            external_id=f"sra-{game_id}-act-{sha256(key_src.encode()).hexdigest()[:12]}",
            title=a_title,
            url=url,
            body="\n".join(lines),
            content_kind="official_article",
        ))
    return items


async def read_sra_activities(game_id: str) -> list[CollectedAnnouncement]:
    url = f"{SRA_API_BASE}/{game_id}.json"
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    transport = httpx.AsyncHTTPTransport(retries=2)
    async with httpx.AsyncClient(timeout=15.0, headers=headers, transport=transport) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        try:
            payload = resp.json()
        except ValueError as exc:
            raise ArchiveUnavailable(f"SRA 活动接口({game_id})返回非有效 JSON") from exc
        return parse_sra_payload(game_id, payload)
