import re
from urllib.parse import urlsplit

import httpx
from bs4 import BeautifulSoup

from workers.collectors.official_pages import ArchiveUnavailable

CALENDAR_URL = "https://m.3839.com/timeline.html"
DISCOVERY_SOURCE = {
    "collector": "launch_discovery",
    "source_key": "launch-discovery-cn",
    "source_name": "好游快爆新游时间表",
    "game": "",
    "source_url": CALENDAR_URL,
}
GAME_PATH = re.compile(r"/a/(\d+)\.htm")
INTEREST = re.compile(r"二次元|国漫|美少女|乙女|动漫|白银之城")
RELEASE = re.compile(r"(?:正式|全平台|国服|全球|定档).{0,8}(?:上线|公测|开服)|\d{1,2}月\d{1,2}日.{0,5}(?:上线|公测|开服)")
OTHER = re.compile(r"测试服|体验服|删档|限量测试|海外|国际服|渠道服|(?:\d+\.\d+|新)版本")


def parse_launch_leads(page: str) -> list[dict]:
    soup = BeautifulSoup(page, "html.parser")
    cards = soup.select(".g-left > a[href]")
    if not cards:
        raise ArchiveUnavailable("好游快爆时间表缺少游戏列表")
    leads = {}
    for card in cards:
        link = urlsplit(card["href"])
        path = GAME_PATH.fullmatch(link.path)
        if not path or (link.netloc and link.netloc != "m.3839.com"):
            continue
        heading = card.select_one(".g-name em")
        tags = card.select_one(".g-tags")
        info = card.select_one(".g-info")
        if heading is None or info is None:
            continue
        name = heading.get_text(" ", strip=True)
        for score in info.select(".score"):
            score.decompose()
        hint = info.get_text(" ", strip=True)
        labels = tags.get_text(" ", strip=True) if tags else ""
        if INTEREST.search(name + labels) and RELEASE.search(name + " " + hint) and not OTHER.search(name + " " + hint):
            leads[path[1]] = {
                "game_id": path[1], "name": name[:150], "hint": hint[:180],
                "url": "https://m.3839.com" + link.path,
            }
    return list(leads.values())[:30]


def discover_launches() -> dict:
    response = httpx.get(CALENDAR_URL, timeout=15)
    response.raise_for_status()
    leads = parse_launch_leads(response.text)
    return {"announcements": 0, "events": 0, "rejected": 0, "launch_leads": leads}


TEST_CALENDAR = {
    "collector": "calendar_17173",
    "source_key": "launch-17173-cn",
    "source_name": "17173 新游测试表",
    "game": "",
    "source_url": "https://www.17173.com/d/ceshibiao/",
}


def parse_17173_leads(page: str, today=None):
    from datetime import date, datetime
    from zoneinfo import ZoneInfo
    from workers.collectors.taptap_launches import WATCHLIST_TITLES

    today = today or datetime.now(ZoneInfo("Asia/Shanghai")).date()
    rows = BeautifulSoup(page, "html.parser").select("table.game-list tr[data-url]")
    if not rows or not any(row.select_one("td.status") for row in rows):
        raise ArchiveUnavailable("17173 测试表结构异常")
    leads = {}
    for row in rows:
        kind, title, day = (row.select_one(css) for css in ("td.status", ".game-info .name", ".date"))
        match = re.fullmatch(r"https://newgame[.]17173[.]com/game-info-([0-9]{1,10})[.]html", row["data-url"])
        if not (match and kind and title and day) or kind.get_text(strip=True) not in {"公测", "首发", "正式上线"}:
            continue
        name = title.get_text(strip=True)
        if not name or not (INTEREST.search(row.get_text(" ", strip=True)) or "国漫" in row.get_text()
                            or any(game in name for game in WATCHLIST_TITLES)):
            continue
        try:
            month, number = map(int, day.get_text(strip=True).split("/"))
            launch = date(today.year + int(today.month - month > 6), month, number)
        except ValueError:
            continue
        if not -7 <= (launch - today).days <= 180:
            continue
        # Reserve a separate numeric namespace for manual review keys.
        key = "1717300000" + match[1].zfill(10)
        leads[key] = {"game_id": key, "name": name[:150], "url": row["data-url"],
                      "hint": f"17173 · {launch.isoformat()} {kind.get_text(strip=True)}（待官方核验）"}
    return list(leads.values())[:30]


def discover_17173():
    response = httpx.get(TEST_CALENDAR["source_url"], timeout=15)
    response.raise_for_status()
    return {"announcements": 0, "events": 0, "rejected": 0,
            "launch_leads": parse_17173_leads(response.text)}
