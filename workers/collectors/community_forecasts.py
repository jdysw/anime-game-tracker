import json
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from workers.collectors.http_client import official_http_client, request_with_retry
from bs4 import BeautifulSoup

from apps.api.community_forecasts import (
    FEEDS,
    SNAPSHOT_ID,
    load_forecast_aliases,
    make_candidate_key,
    make_forecast_id,
    read_forecast_snapshot_full,
)
from workers.collectors.items import CollectedAnnouncement
from workers.collectors.official_pages import ArchiveUnavailable, PageUnavailable

NTE_VERSION = re.compile(r"(?<![\d.])(\d+\.\d+)\s*版本")
NTE_PHASE = re.compile(r"^[①②\s]*(上半|下半)[：:]\s*([\u4e00-\u9fff]{2,12})[，,。\s]*")
NTE_DATE = re.compile(r"(20\d{2})[./年-](\d{1,2})[./月-](\d{1,2})")
WUWA_SLOT = re.compile(r"\bV\s*(\d+\.\d+)\s*·\s*Phase\s*([12])\b")
MONTHS = {month: index for index, month in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(), 1)}
WUWA_START = re.compile(r"\b(" + "|".join(MONTHS) + r")\s+(\d{1,2}),\s*\d{1,2}:\d{2}", re.I)


def _row(key, version, phase, title, aliases, estimate, evidence, kind="banner", *, raw_slug="", candidate_key=""):
    row = {
        "id": key, "version": version, "phase": phase, "title": title, "aliases": list(aliases),
        "kind": kind, "estimated_on": estimate.isoformat() if estimate else None,
        "evidence": evidence,
    }
    if raw_slug:
        row["raw_slug"] = raw_slug
    if candidate_key:
        row["candidate_key"] = candidate_key
    return row


def _resolve_nte_slug(name: str, aliases_map: dict[str, tuple[str, ...]]) -> tuple[str, tuple[str, ...]]:
    for slug, names in aliases_map.items():
        if name in names:
            return slug, names
    return name, (name,)


def _taptap_rows(feed, page, today, aliases_map):
    title = page.select_one(".moment-head__title")
    game = page.select_one('a[href*="/app/714119"], a[href*="/group/805079"]')
    if not title or not (game or feed.game in title.get_text(" ", strip=True)):
        raise ArchiveUnavailable(f"无法确认 TapTap 预测原帖属于{feed.game}")
    lines = [node.get_text(" ", strip=True) for node in page.select(".moment-detail__main-inner .tap-rich-content__row")]
    if any(re.fullmatch(r"(?:卡池)?预测已?(?:撤回|取消)[。！!]?", line) for line in lines):
        return [], []
    version = NTE_VERSION.search(title.get_text(" ", strip=True))
    start = next((index for index, line in enumerate(lines) if "卡池" in line and "预测" in line), None)
    if not version or start is None:
        raise ArchiveUnavailable("TapTap 预测段落格式发生变化")
    rows = []
    game_slug = feed.game_slug or "nte"
    for line in lines[start + 1:]:
        if re.search(r"^[^\d]{0,3}[一二三四五六七八九十]+、", line):
            break
        if not (match := NTE_PHASE.match(line)):
            continue
        phase, name = match.groups()
        first = NTE_DATE.search(line)
        if not first:
            raise ArchiveUnavailable("TapTap 预测条目缺少可核对日期")
        estimate = date(*map(int, first.groups()))
        if estimate > today + timedelta(days=90):
            raise ArchiveUnavailable("TapTap 预测日期超出近期范围")
        raw_slug, aliases = _resolve_nte_slug(name, aliases_map)
        key = f"{game_slug}-{raw_slug}" if version[1] == "1.6" and raw_slug in aliases_map else make_forecast_id(
            game_slug, version[1], "banner", phase, raw_slug,
        )
        cand_key = make_candidate_key(feed.key, version[1], phase, raw_slug)
        rows.append(_row(
            key, version[1], phase, aliases[0], aliases,
            estimate if phase == "上半" else None, line,
            raw_slug=raw_slug, candidate_key=cand_key,
        ))
        if phase == "上半":
            ver_key = make_forecast_id(game_slug, version[1], "version", "", "")
            ver_cand = make_candidate_key(feed.key, version[1], "", "version")
            rows.append(_row(
                ver_key, version[1], "", f"{version[1]} 版本更新", (version[1] + "版本",),
                estimate, line, "version", raw_slug="version", candidate_key=ver_cand,
            ))
    if not rows:
        raise ArchiveUnavailable("TapTap 预测段落没有可识别项目")
    return rows, []


def _wuwa_rows(feed, page, today, aliases_map):
    heading = page.find("p", string=lambda value: value and value.strip() == "Upcoming Banners")
    if not heading:
        raise ArchiveUnavailable("WuWaBuild 未找到近期卡池列表")
    cards = heading.parent.select('a[href^="/resonators/"]')
    if not cards:
        raise ArchiveUnavailable("WuWaBuild 卡池卡片格式发生变化")
    rows = []
    pending_rows = []
    game_slug = feed.game_slug or "wuwa"
    for card in cards:
        text = card.get_text(" ", strip=True)
        slot = WUWA_SLOT.search(text)
        description = next((p.get_text(" ", strip=True) for p in card.select("p")
                            if p.get_text(" ", strip=True).startswith(("Expected first limited", "Expected second limited"))), None)
        if not slot or not description:
            continue
        if not (start := WUWA_START.search(text)):
            raise ArchiveUnavailable("WuWaBuild 预测卡片缺少日期")
        version, number = slot.groups()
        phase = "上半" if number == "1" else "下半"
        month, day = MONTHS[start[1].upper()], int(start[2])
        estimates = []
        for year in (today.year, today.year + 1):
            try:
                estimate = date(year, month, day)
            except ValueError:
                continue
            if today - timedelta(days=2) <= estimate <= today + timedelta(days=90):
                estimates.append(estimate)
        if len(estimates) != 1:
            continue
        slug = card["href"].rsplit("/", 1)[-1].strip().lower()
        aliases = aliases_map.get(slug)
        key = f"{game_slug}-{slug}" if version == "4.0" and aliases else make_forecast_id(
            game_slug, version, "banner", phase, slug,
        )
        cand_key = make_candidate_key(feed.key, version, phase, slug)
        evidence = f"{description} · {start[0]}"
        if aliases:
            rows.append(_row(
                key, version, phase, aliases[0], aliases, estimates[0], evidence,
                raw_slug=slug, candidate_key=cand_key,
            ))
        else:
            display_name = slug.replace("-", " ").title()
            pending_rows.append(_row(
                key, version, phase, display_name, (display_name,), estimates[0], evidence,
                raw_slug=slug, candidate_key=cand_key,
            ))
    return rows, pending_rows


PARSERS = {
    "taptap_moment": _taptap_rows,
    "wuwa_build": _wuwa_rows,
}


async def read_community_forecasts(source_key, *, today=None):
    feed = FEEDS[source_key]
    today = today or datetime.now(ZoneInfo("Asia/Shanghai")).date()
    aliases_by_game = load_forecast_aliases()
    aliases_map = aliases_by_game.get(feed.game_slug, {})
    async with official_http_client(timeout=15, headers={"User-Agent": "anime-game-tracker/1.0 (forecast index)"}) as client:
        response = await request_with_retry(client, "GET", feed.url, raise_for_status=False)
    if feed.parser == "taptap_moment" and response.status_code == 410:
        rows, pending_rows = [], []
    else:
        response.raise_for_status()
        page = BeautifulSoup(response.text, "html.parser")
        parser = PARSERS[feed.parser]
        try:
            rows, pending_rows = parser(feed, page, today, aliases_map)
        except ArchiveUnavailable as exc:
            if feed.parser == "taptap_moment":
                raise PageUnavailable("TapTap 预测页不可用") from exc
            raise
    payload = {"format": 1, "rows": rows}
    if pending_rows:
        payload["pending_rows"] = pending_rows
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    read_forecast_snapshot_full(body)
    return [CollectedAnnouncement(external_id=SNAPSHOT_ID, title=feed.name, url=feed.url, body=body)]
