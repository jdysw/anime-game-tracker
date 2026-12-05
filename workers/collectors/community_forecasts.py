import json
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
from bs4 import BeautifulSoup

from apps.api.community_forecasts import FEEDS, SNAPSHOT_ID, TAPTAP, read_forecast_snapshot
from workers.collectors.items import CollectedAnnouncement
from workers.collectors.official_pages import ArchiveUnavailable

NTE_VERSION = re.compile(r"(?<![\d.])(\d+\.\d+)\s*版本")
NTE_PHASE = re.compile(r"^[①②\s]*(上半|下半)[：:]\s*([\u4e00-\u9fff]{2,12})[，,。\s]*")
NTE_DATE = re.compile(r"(20\d{2})[./年-](\d{1,2})[./月-](\d{1,2})")
WUWA_SLOT = re.compile(r"\bV\s*(\d+\.\d+)\s*·\s*Phase\s*([12])\b")
MONTHS = {month: index for index, month in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(), 1)}
WUWA_START = re.compile(r"\b(" + "|".join(MONTHS) + r")\s+(\d{1,2}),\s*\d{1,2}:\d{2}", re.I)
WUWA_NAMES = {"anna": ("安娜", "Anna"), "lucielle": ("露希尔", "露希爾", "Lucielle")}


def _row(key, version, phase, title, aliases, estimate, evidence, kind="banner"):
    return {
        "id": key, "version": version, "phase": phase, "title": title, "aliases": list(aliases),
        "kind": kind, "estimated_on": estimate.isoformat() if estimate else None,
        "evidence": evidence,
    }


def _taptap_rows(page, today):
    title = page.select_one(".moment-head__title")
    game = page.select_one('a[href*="/app/714119"], a[href*="/group/805079"]')
    if not title or not (game or TAPTAP.game in title.get_text(" ", strip=True)):
        raise ArchiveUnavailable("无法确认 TapTap 预测原帖属于异环")
    lines = [node.get_text(" ", strip=True) for node in page.select(".moment-detail__main-inner .tap-rich-content__row")]
    if any(re.fullmatch(r"(?:卡池)?预测已?(?:撤回|取消)[。！!]?", line) for line in lines):
        return []
    version = NTE_VERSION.search(title.get_text(" ", strip=True))
    start = next((index for index, line in enumerate(lines) if "卡池" in line and "预测" in line), None)
    if not version or start is None:
        raise ArchiveUnavailable("TapTap 预测段落格式发生变化")
    rows = []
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
        key = "nte-nitsa" if phase == "上半" else "nte-hotori"
        rows.append(_row(key, version[1], phase, name, (name,), estimate if phase == "上半" else None, line))
        if phase == "上半":
            rows.append(_row(f"version-nte-{version[1].replace('.', '')}", version[1], "",
                             f"{version[1]} 版本更新", (version[1] + "版本",), estimate, line, "version"))
    if not rows:
        raise ArchiveUnavailable("TapTap 预测段落没有可识别项目")
    return rows


def _wuwa_rows(page, today):
    heading = page.find("p", string=lambda value: value and value.strip() == "Upcoming Banners")
    if not heading:
        raise ArchiveUnavailable("WuWaBuild 未找到近期卡池列表")
    cards = heading.parent.select('a[href^="/resonators/"]')
    if not cards:
        raise ArchiveUnavailable("WuWaBuild 卡池卡片格式发生变化")
    rows = []
    for card in cards:
        text = card.get_text(" ", strip=True)
        slot = WUWA_SLOT.search(text)
        description = next((p.get_text(" ", strip=True) for p in card.select("p")
                            if p.get_text(" ", strip=True).startswith(("Expected first limited", "Expected second limited"))), None)
        aliases = WUWA_NAMES.get(card["href"].rsplit("/", 1)[-1])
        if not slot or not description or not aliases:
            continue
        if not (start := WUWA_START.search(text)):
            raise ArchiveUnavailable("WuWaBuild 预测卡片缺少日期")
        version, number = slot.groups()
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
        slug = card["href"].rsplit("/", 1)[-1]
        key = f"wuwa-{slug}" if version == "4.0" else f"wuwa-{version}-{slug}"
        evidence = f"{description} · {start[0]}"
        rows.append(_row(key, version, "上半" if number == "1" else "下半", aliases[0], aliases,
                         estimates[0], evidence))
    return rows


async def read_community_forecasts(source_key, *, today=None):
    feed = FEEDS[source_key]
    today = today or datetime.now(ZoneInfo("Asia/Shanghai")).date()
    async with httpx.AsyncClient(timeout=15, headers={"User-Agent": "anime-game-tracker/1.0 (forecast index)"}) as client:
        response = await client.get(feed.url)
    if feed == TAPTAP and response.status_code in {404, 410}:
        rows = []
    else:
        response.raise_for_status()
        page = BeautifulSoup(response.text, "html.parser")
        rows = _taptap_rows(page, today) if feed == TAPTAP else _wuwa_rows(page, today)
    body = json.dumps({"format": 1, "rows": rows}, ensure_ascii=False, sort_keys=True)
    read_forecast_snapshot(body)
    return [CollectedAnnouncement(external_id=SNAPSHOT_ID, title=feed.name, url=feed.url, body=body)]
