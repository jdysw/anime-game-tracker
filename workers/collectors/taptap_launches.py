import json
from datetime import datetime, timedelta, timezone

from workers.collectors.http_client import fetch_text, official_http_client
from bs4 import BeautifulSoup

from workers.collectors.official_pages import PageUnavailable
from workers.collectors.items import CollectedAnnouncement

TAPTAP_UPCOMING_URL = "https://www.taptap.cn/upcoming"
TAPTAP_LAUNCH_SOURCE = {
    "collector": "taptap_launches",
    "source_key": "taptap-cn-launches",
    "source_name": "TapTap 国服新游日历",
    "game": "新游开服",
    "source_url": TAPTAP_UPCOMING_URL,
}
TZ_SHANGHAI = timezone(timedelta(hours=8))
LAUNCH_TYPES = {"首发", "上线", "公测", "正式上线", "全平台公测"}
ANIME_TAGS = {"二次元", "美少女", "国漫", "日漫", "番剧改编", "动漫", "抽卡", "乙女", "日式RPG"}
EXCLUDE_TAGS = {"SLG", "三国", "传奇", "棋牌", "捕鱼", "体育", "竞速"}
WATCHLIST_TITLES = (
    "无限大", "蓝色星原", "星布谷地", "望月", "异环", "异人之下",
    "伍六七", "少女前线", "明日方舟", "重返未来", "崩坏", "原神", "绝区零", "鸣潮", "不完全燃烧",
)
DEDUP_OFFICIAL_TITLES = {"白银之城"}


def _deref(nuxt: list, idx, depth: int = 0):
    if depth > 6:
        return idx
    if isinstance(idx, int) and 0 <= idx < len(nuxt):
        value = nuxt[idx]
    elif isinstance(idx, (list, dict)):
        value = idx
    else:
        return idx
    if isinstance(value, list):
        if len(value) == 2 and value[0] in ("ShallowReactive", "Reactive", "Ref", "ShallowRef"):
            return _deref(nuxt, value[1], depth + 1)
        return [_deref(nuxt, item, depth + 1) for item in value]
    if isinstance(value, dict):
        return {key: _deref(nuxt, val, depth + 1) for key, val in value.items()}
    return value


def _is_anime_launch(title: str, tags: list[str], description: str) -> bool:
    tag_set = set(tags)
    if tag_set & ANIME_TAGS:
        return True
    if any(name in title for name in WATCHLIST_TITLES):
        return True
    if tag_set & EXCLUDE_TAGS:
        return False
    return any(kw in description for kw in ("二次元", "美少女", "动漫", "国漫", "都市开放世界"))


def parse_taptap_upcoming_html(html_text: str) -> list[CollectedAnnouncement]:
    soup = BeautifulSoup(html_text, "html.parser")
    nuxt_tag = soup.find("script", id="__NUXT_DATA__")
    if not nuxt_tag or not nuxt_tag.string:
        raise ValueError("TapTap 新游日历缺少页面数据")
    nuxt = json.loads(nuxt_tag.string)

    if not isinstance(nuxt, list) or not any(
        isinstance(row, dict) and {"game_id", "sub_event_type_title", "app_card_info"} <= row.keys()
        for row in nuxt
    ):
        raise PageUnavailable("TapTap 日历条目结构异常")
    descriptions: dict[int, str] = {}
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            payload = json.loads(script.string or "")
        except json.JSONDecodeError:
            continue
        if payload.get("@type") == "Event" and payload.get("url"):
            tail = str(payload["url"]).rstrip("/").rsplit("/", 1)[-1]
            if tail.isdigit() and payload.get("description"):
                descriptions[int(tail)] = str(payload["description"]).strip()

    items: list[CollectedAnnouncement] = []
    seen_keys: set[str] = set()
    for index, raw in enumerate(nuxt):
        if not (isinstance(raw, dict) and "game_id" in raw and "sub_event_type_title" in raw and "app_card_info" in raw):
            continue
        entry = _deref(nuxt, index)
        sub_type = (entry.get("sub_event_type_title") or "").strip()
        if sub_type not in LAUNCH_TYPES:
            continue
        game_id = entry.get("game_id")
        start_ts = entry.get("start_time")
        if not isinstance(game_id, int) or not isinstance(start_ts, int) or start_ts < 1_700_000_000:
            continue
        app = entry.get("app_card_info") or {}
        game_title = (app.get("title") or "").strip()
        if not game_title or game_title in DEDUP_OFFICIAL_TITLES:
            continue
        tags = [
            str(tag.get("value")).strip()
            for tag in (app.get("tags") or [])
            if isinstance(tag, dict) and tag.get("value")
        ]
        description = descriptions.get(game_id, "")
        if not _is_anime_launch(game_title, tags, description):
            continue

        dt = datetime.fromtimestamp(start_ts, TZ_SHANGHAI)
        is_date_only = bool(entry.get("is_date_only"))
        day_str = dt.strftime("%Y-%m-%d")
        time_str = day_str if is_date_only else dt.strftime("%Y-%m-%d %H:%M")
        ext_id = f"{game_id}-{day_str}"
        if ext_id in seen_keys:
            continue
        seen_keys.add(ext_id)

        icon = app.get("icon") or {}
        icon_url = ""
        if isinstance(icon, dict):
            for field in ("medium_url", "small_url", "url"):
                val = icon.get(field)
                if isinstance(val, str) and val.strip().startswith("https://"):
                    icon_url = val.strip()
                    break

        title = f"《{game_title}》{sub_type}"
        lines = [
            f"游戏：{game_title}",
            f"事件类型：{sub_type}",
            f"开服时间：{time_str}（北京时间）",
        ]
        if icon_url:
            lines.append(f"图标：{icon_url}")
        if tags:
            lines.append("标签：" + " / ".join(tags[:6]))
        if description:
            lines.append(f"简介：{description}")
        lines.append(f"来源：TapTap 即将上线日历 https://www.taptap.cn/app/{game_id}")

        items.append(CollectedAnnouncement(
            external_id=ext_id,
            title=title,
            url=f"https://www.taptap.cn/app/{game_id}",
            body="\n".join(lines),
            content_kind="official_article",
        ))
    return items


async def read_taptap_launches() -> list[CollectedAnnouncement]:
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    async with official_http_client(timeout=25.0, follow_redirects=True, headers=headers) as client:
        page = await fetch_text(client, "GET", TAPTAP_UPCOMING_URL, label="TapTap 新游日历")
    try:
        return parse_taptap_upcoming_html(page)
    except (ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
        raise PageUnavailable("TapTap 日历页不可用") from exc
