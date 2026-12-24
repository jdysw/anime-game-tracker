import json
import os
import re
import subprocess
from tempfile import NamedTemporaryFile
import logging
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path

from sqlalchemy.orm import Session

from apps.api.kv_store import (
    HEALTH_SNAPSHOT_KEY,
    SELFCHECK_SNAPSHOT_KEY,
    load_kv_snapshot,
    save_kv_snapshot,
)
from workers.collectors.items import CollectedAnnouncement, CollectionResult
from workers.collectors.official_pages import ArchiveUnavailable
from workers.collectors.re1999_notice import NOTICE_URL, parse_r1999_notice

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
BRIDGE_SCRIPT = REPO_ROOT / "workers" / "gacha_core_bridge.mjs"
DATA_DIR = REPO_ROOT / ".data"
CACHE_FILE = DATA_DIR / "gacha_core_cache.json"
HEALTH_FILE = DATA_DIR / "gacha_core_health.json"
SELFCHECK_FILE = DATA_DIR / "gacha_core_selfcheck.json"
TZ_SHANGHAI = timezone(timedelta(hours=8))

GACHA_CORE_SOURCE = {
    "collector": "gacha_core",
    "source_key": "gacha-core-cn",
    "source_name": "gacha-calendar-core 聚合引擎",
    "game": "聚合卡池",
    "source_url": "https://github.com/EastMG/dsh-gacha-calendar",
}

# Map upstream gacha-calendar-core IDs to our canonical CN game names.
GAME_NAME_MAP: dict[str, str] = {
    "genshin": "原神",
    "hsr": "崩坏：星穹铁道",
    "zzz": "绝区零",
    "wuwa": "鸣潮",
    "arknights": "明日方舟",
    "endfield": "明日方舟：终末地",
    "r1999": "重返未来：1999",
    "nte": "异环",
    "promilia": "蓝色星原：旅谣",
    "ba-cn": "蔚蓝档案",
    "wxnn": "无限暖暖",
    "gf2": "少女前线2：追放",
    "zspms": "战双帕弥什",
    "bh3": "崩坏3",
    "p5x": "女神异闻录：夜幕魅影",
    "wqmt": "无期迷途",
    "wuhuamixin": "物华弥新",
    "fgo": "Fate/Grand Order",
    "hl": "碧蓝航线",
}

# Default games enabled for gacha-core banner/event supplementation.
# Override via TRACKER_GACHA_CORE_GAMES="r1999,nte,ba-cn,wxnn,..." to onboard more games.
DEFAULT_ENABLED_GAMES = ("r1999", "nte")


def enabled_gacha_core_games() -> list[str]:
    raw = os.getenv("TRACKER_GACHA_CORE_GAMES", "").strip()
    if raw:
        return [item.strip() for item in raw.split(",") if item.strip()]
    return list(DEFAULT_ENABLED_GAMES)


def _fmt_ts(ts_ms: int | float | None) -> str | None:
    if not isinstance(ts_ms, (int, float)) or ts_ms < 1_700_000_000_000:
        return None
    return datetime.fromtimestamp(ts_ms / 1000, TZ_SHANGHAI).strftime("%Y-%m-%d %H:%M")


def _clean_role(raw: str) -> str:
    return re.sub(r"[（(][^）)]*[）)]", "", raw).strip()


def _parse_mmdd_range(text: str, ref_dt: datetime) -> tuple[str, str] | None:
    m = re.search(
        r"(?:(\d{4})-)?(\d{2})-(\d{2})\s+(\d{2}:\d{2})\s*~\s*(?:(\d{4})-)?(\d{2})-(\d{2})\s+(\d{2}:\d{2})",
        text or "",
    )
    if not m:
        return None
    y1, mo1, d1, t1, y2, mo2, d2, t2 = m.groups()
    year1 = int(y1) if y1 else ref_dt.year
    year2 = int(y2) if y2 else year1
    if not y1 and int(mo1) - ref_dt.month > 6:
        year1 -= 1
        year2 = year1
    if not y2 and (int(mo2), int(d2)) < (int(mo1), int(d1)):
        year2 = year1 + 1
    return f"{year1:04d}-{int(mo1):02d}-{int(d1):02d} {t1}", f"{year2:04d}-{int(mo2):02d}-{int(d2):02d} {t2}"


def _merge_notice_schedule(current, announced, now_ms):
    if not announced:
        return current
    # Only match by title and exact window. For an active Dec–Jan row the
    # vendor may have reinterpreted the December date against the next year.
    def key(entry, *, omit_year=False):
        title = (entry.get("title") or entry.get("show") or "").split("：", 1)[0].strip()
        start, end = _fmt_ts(entry.get("startTs")), _fmt_ts(entry.get("endTs"))
        if omit_year and start and end:
            start, end = start[5:], end[5:]
        return title, start, end

    exact = {key(entry) for entry in announced}
    rollover = {
        key(entry, omit_year=True) for entry in announced
        if entry["startTs"] <= now_ms <= entry["endTs"] + 59_999
        and _fmt_ts(entry["startTs"])[:4] != _fmt_ts(entry["endTs"])[:4]
    }
    still_current = [
        entry for entry in current
        if isinstance(entry, dict) and key(entry) not in exact
        and not (
            isinstance(entry.get("startTs"), (int, float)) and entry["startTs"] > now_ms
            and key(entry, omit_year=True) in rollover
        )
    ]
    return still_current + announced


def _notice_evidence(entry, lines):
    if entry.get("notice_id"):
        source = f"官方游戏内公告 #{entry['notice_id']}"
        if entry.get("notice_url"):
            source = "官方 TapTap 公告"
        lines.extend([f"{source}：{entry['notice_title']}", f"公告开始原文：{entry['start_quote']}"])
        if entry.get("end_quote"):
            lines.append(f"公告结束原文：{entry['end_quote']}")
        return entry.get("notice_url", NOTICE_URL)
    return GACHA_CORE_SOURCE["source_url"]


def parse_gacha_core_result(payload: dict) -> list[CollectedAnnouncement]:
    ref_ms = payload.get("refreshedAt") or int(datetime.now(TZ_SHANGHAI).timestamp() * 1000)
    ref_dt = datetime.fromtimestamp(ref_ms / 1000, TZ_SHANGHAI)
    items: list[CollectedAnnouncement] = []
    r1999_schedule = parse_r1999_notice(payload.get("r1999Notice"), ref_ms)
    for game_id, info in (payload.get("games") or {}).items():
        if not isinstance(info, dict):
            continue
        game_name = GAME_NAME_MAP.get(game_id) or (info.get("name") or game_id).strip()
        gacha_list = info.get("gacha") if isinstance(info.get("gacha"), list) else []
        if game_id == "r1999":
            gacha_list = _merge_notice_schedule(gacha_list, r1999_schedule.get("gacha"), ref_ms)
            for update in r1999_schedule.get("rotation_updates", []):
                key = f"{game_id}|notice-rotation|{update['notice_key']}"
                lines = [f"游戏：{game_name}", f"轮换征集更新日期：{update['day']}"]
                url = _notice_evidence(update, lines)
                items.append(CollectedAnnouncement(
                    external_id=f"gc-{game_id}-{sha256(key.encode()).hexdigest()[:12]}",
                    title=update["title"][:180], url=url, body="\n".join(lines),
                    content_kind="official_article",
                ))
        # Skip empty-role hover sub-entries when a primary entry already covers the same time window.
        primary_windows_with_roles = {
            (_fmt_ts(e.get("startTs")), _fmt_ts(e.get("endTs")))
            for e in gacha_list
            if isinstance(e, dict) and e.get("source") == "primary" and (e.get("roles") or [])
        }
        emitted_gacha = False
        for entry in gacha_list:
            if not isinstance(entry, dict):
                continue
            start_s = _fmt_ts(entry.get("startTs"))
            end_s = _fmt_ts(entry.get("endTs"))
            if not start_s or not end_s:
                continue
            raw_roles_list = entry.get("roles") or []
            if entry.get("source") == "hover" and not raw_roles_list and (start_s, end_s) in primary_windows_with_roles:
                continue
            raw_title = (entry.get("title") or info.get("banner") or "限定卡池").strip()
            roles = [
                _clean_role(str(r))
                for r in (entry.get("roles") or [])
                if _clean_role(str(r))
            ]
            roles = list(dict.fromkeys(roles))
            if roles and not all(r in raw_title for r in roles[:2]):
                title = f"{raw_title} · {' / '.join(roles)}"
            else:
                title = raw_title
            if not any(k in title for k in ("卡池", "寻访", "祈愿", "跃迁", "频段", "唤取", "征集", "棋盘", "观测")):
                title = f"限定卡池 · {title}"
            lines = [
                f"游戏：{game_name}",
                f"卡池时间：{start_s} ~ {end_s}",
                f"卡池名称：{raw_title}",
            ]
            if roles:
                lines.append(f"UP角色：{' / '.join(roles)}")
            key_src = f"{game_id}|gacha|{raw_title}|{start_s[:10]}|{end_s[:10]}"
            if entry.get("notice_key"):
                key_src = f"{game_id}|notice-gacha|{entry['notice_key']}"
            url = _notice_evidence(entry, lines)
            items.append(CollectedAnnouncement(
                external_id=f"gc-{game_id}-{sha256(key_src.encode()).hexdigest()[:12]}",
                title=title[:180],
                url=url,
                body="\n".join(lines),
                content_kind="official_article",
            ))
            emitted_gacha = True

        # Fallback to top-level banner/bannerDates if gacha[] array was empty
        if not emitted_gacha and info.get("banner") and info.get("bannerDates"):
            parsed_range = _parse_mmdd_range(str(info.get("bannerDates")), ref_dt)
            if parsed_range:
                start_s, end_s = parsed_range
                raw_banner = str(info["banner"]).strip()
                raw_roles = str(info.get("roles") or "").strip()
                role_names = list(dict.fromkeys(
                    _clean_role(p) for p in re.split(r"[、/／，,]", raw_roles) if _clean_role(p)
                ))
                title = f"{raw_banner} · {' / '.join(role_names)}" if role_names and role_names[0] not in raw_banner else raw_banner
                if not any(k in title for k in ("卡池", "寻访", "祈愿", "跃迁", "频段", "唤取", "征集", "棋盘", "观测")):
                    title = f"限定卡池 · {title}"
                lines = [
                    f"游戏：{game_name}",
                    f"卡池时间：{start_s} ~ {end_s}",
                    f"卡池名称：{raw_banner}",
                ]
                if role_names:
                    lines.append(f"UP角色：{' / '.join(role_names)}")
                key_src = f"{game_id}|banner|{raw_banner}|{start_s[:10]}|{end_s[:10]}"
                items.append(CollectedAnnouncement(
                    external_id=f"gc-{game_id}-{sha256(key_src.encode()).hexdigest()[:12]}",
                    title=title[:180],
                    url=GACHA_CORE_SOURCE["source_url"],
                    body="\n".join(lines),
                    content_kind="official_article",
                ))

        # Non-banner limited-time activities (visibility controlled by frontend toggle)
        events_list = info.get("events") if isinstance(info.get("events"), list) else []
        if game_id == "r1999":
            events_list = _merge_notice_schedule(events_list, r1999_schedule.get("events"), ref_ms)
        emitted_events = False
        seen_event_keys: set[str] = set()
        for entry in events_list:
            if not isinstance(entry, dict):
                continue
            start_s = _fmt_ts(entry.get("startTs"))
            end_s = _fmt_ts(entry.get("endTs"))
            raw_title = (entry.get("title") or entry.get("show") or "").strip()
            if not raw_title or not start_s or not end_s:
                continue
            dedupe = (f"{raw_title}|{start_s}|{end_s}" if game_id == "r1999"
                      else f"{raw_title}|{start_s[:10]}|{end_s[:10]}")
            if dedupe in seen_event_keys:
                continue
            seen_event_keys.add(dedupe)
            category = (entry.get("category") or "").strip()
            lines = [
                f"游戏：{game_name}",
                f"活动时间：{start_s} ~ {end_s}",
                f"活动名称：{raw_title}",
            ]
            if category:
                lines.append(f"活动分类：{category}")
            key_src = f"{game_id}|event|{raw_title}|{start_s[:10]}|{end_s[:10]}"
            if entry.get("notice_key"):
                key_src = f"{game_id}|notice-event|{entry['notice_key']}"
            url = _notice_evidence(entry, lines)
            items.append(CollectedAnnouncement(
                external_id=f"gc-{game_id}-ev-{sha256(key_src.encode()).hexdigest()[:12]}",
                title=raw_title[:180],
                url=url,
                body="\n".join(lines),
                content_kind="official_article",
            ))
            emitted_events = True

        if not emitted_events and info.get("event") and info.get("eventDates"):
            parsed_range = _parse_mmdd_range(str(info.get("eventDates")), ref_dt)
            if parsed_range:
                start_s, end_s = parsed_range
                raw_title = str(info["event"]).strip()
                lines = [
                    f"游戏：{game_name}",
                    f"活动时间：{start_s} ~ {end_s}",
                    f"活动名称：{raw_title}",
                ]
                key_src = f"{game_id}|event|{raw_title}|{start_s[:10]}|{end_s[:10]}"
                items.append(CollectedAnnouncement(
                    external_id=f"gc-{game_id}-ev-{sha256(key_src.encode()).hexdigest()[:12]}",
                    title=raw_title[:180],
                    url=GACHA_CORE_SOURCE["source_url"],
                    body="\n".join(lines),
                    content_kind="official_article",
                ))
    return items


def run_gacha_core_bridge(command: str, games: list[str] | None = None, *, timeout: int = 90) -> dict:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    cmd = ["node", str(BRIDGE_SCRIPT), command, "--cache", str(CACHE_FILE)]
    if games:
        cmd.extend(["--games", ",".join(games)])
    env = os.environ.copy()
    if any(env.get(key) for key in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy")):
        env.setdefault("NODE_USE_ENV_PROXY", "1")
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=timeout, env=env)
    proc.check_returncode()
    try:
        payload = json.loads(proc.stdout)
    except ValueError as exc:
        raise ArchiveUnavailable("卡池引擎输出不是有效 JSON") from exc
    if not isinstance(payload, dict):
        raise ArchiveUnavailable("卡池引擎输出结构异常")
    return payload


def write_snapshot(path: Path, payload: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = NamedTemporaryFile(dir=path.parent, delete=False, encoding="utf-8", mode="w")
    temp = Path(stream.name)
    try:
        with stream:
            json.dump(payload, stream, ensure_ascii=False)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)





def run_gacha_core_self_check(games: list[str] | None = None, *, engine=None) -> dict:
    target = games or enabled_gacha_core_games()
    result = run_gacha_core_bridge("self-check", target, timeout=120)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    write_snapshot(SELFCHECK_FILE, result)
    save_kv_snapshot(engine, SELFCHECK_SNAPSHOT_KEY, result)
    return result


def load_gacha_core_health(db: Session | None = None) -> dict:
    data: dict = {}
    if db is not None:
        if (last_refresh := load_kv_snapshot(db, HEALTH_SNAPSHOT_KEY)) is not None:
            data["last_refresh"] = last_refresh
        if (last_self_check := load_kv_snapshot(db, SELFCHECK_SNAPSHOT_KEY)) is not None:
            data["last_self_check"] = last_self_check
    if "last_refresh" not in data and HEALTH_FILE.exists():
        try:
            data["last_refresh"] = json.loads(HEALTH_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            logging.getLogger(__name__).warning("Unreadable gacha health snapshot", exc_info=True)
    if "last_self_check" not in data and SELFCHECK_FILE.exists():
        try:
            data["last_self_check"] = json.loads(SELFCHECK_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            logging.getLogger(__name__).warning("Unreadable gacha health snapshot", exc_info=True)
    return data


async def read_gacha_core(*, engine=None) -> CollectionResult:
    games = enabled_gacha_core_games()
    payload = run_gacha_core_bridge("refresh", games, timeout=90)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not isinstance(payload.get("games"), dict) or not isinstance(payload.get("health"), dict):
        raise ArchiveUnavailable("卡池引擎缺少游戏或健康状态")
    health_snapshot = {
        "version": payload.get("version"),
        "refreshedAt": payload.get("refreshedAt"),
        "games": games,
        "health": payload.get("health"),
    }
    write_snapshot(HEALTH_FILE, health_snapshot)
    save_kv_snapshot(engine, HEALTH_SNAPSHOT_KEY, health_snapshot)
    health = payload.get("health") or {}
    details = health.get("details") or {}
    if not isinstance(details, dict):
        raise ArchiveUnavailable("无法识别卡池引擎健康报告")
    components = {}
    available = {}
    for key in games:
        info = (payload.get("games") or {}).get(key)
        detail = details.get(key) or {}
        if not isinstance(info, dict):
            components[key + "/gacha"] = components[key + "/event"] = "failed"
            continue
        usable = dict(info)
        for channel in ("gacha", "event"):
            failure = detail.get(channel + "Fail") or info.get(channel + "Fail") or {}
            state = "ok"
            if detail.get(channel + "Stale") or info.get(channel + "Stale"):
                state = "stale"
            elif failure:
                state = "nomatch" if failure.get("kind") == "nomatch" else "failed"
            elif not detail and health.get("down", 0) >= len(games):
                state = "failed"
            elif detail.get("status") == "nomatch" and not failure:
                state = "nomatch"
            elif detail.get("status") == "down" and not (detail.get("eventFail") or detail.get("gachaFail")):
                state = "failed"
            components[f"{key}/{channel}"] = state
            if state == "failed":
                for field in (("gacha", "banner", "bannerDates") if channel == "gacha" else ("events", "event", "eventDates")):
                    usable.pop(field, None)
        if any(components[f"{key}/{channel}"] != "failed" for channel in ("gacha", "event")):
            available[key] = usable
    if not available:
        raise ArchiveUnavailable("卡池引擎全部游戏不可用")
    items = parse_gacha_core_result({**payload, "games": available})
    return CollectionResult(items, components, len(available))
