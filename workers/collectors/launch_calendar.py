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
