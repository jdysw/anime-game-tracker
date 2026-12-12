import html

import httpx
from bs4 import BeautifulSoup

from workers.collectors.http_client import fetch_json, official_http_client
from workers.collectors.items import CollectedAnnouncement, CollectionResult
from workers.collectors.official_pages import ArchiveUnavailable

WUWA_JSON_BASE = "https://media-cdn-mingchao.kurogame.com/akiwebsite/website2.0/json/G152/zh"
KUROBBS_WIKI_HOME_API = "https://api.kurobbs.com/wiki/core/homepage/getPage"
KUROBBS_WIKI_ENTRY_API = "https://api.kurobbs.com/wiki/core/catalogue/item/getEntryDetail"
KUROBBS_WIKI_HEADERS = {"User-Agent": "Mozilla/5.0", "source": "h5", "wiki_type": "9"}
WUWA_SOURCE = {
    "collector": "wuwa",
    "source_key": "wuwa-cn",
    "source_name": "鸣潮国服官网",
    "game": "鸣潮",
    "source_url": "https://mc.kurogames.com/main/news",
}
MAX_ITEMS = 12


def _html_to_text(raw_html: str) -> str:
    soup = BeautifulSoup(html.unescape(raw_html or ""), "html.parser")
    for br in soup.find_all("br"):
        br.replace_with("\n")
    return "\n".join(line.strip() for line in soup.get_text("\n").splitlines() if line.strip())


def _extract_images(raw_html: str) -> list[str]:
    soup = BeautifulSoup(html.unescape(raw_html or ""), "html.parser")
    urls = []
    for img in soup.find_all("img"):
        src = (img.get("src") or "").strip()
        if src.startswith("https://") and src not in urls:
            urls.append(src)
    return urls


def parse_wuwa_article(payload: dict) -> CollectedAnnouncement | None:
    article_id = payload.get("articleId")
    title = (payload.get("articleTitle") or "").strip()
    raw_content = payload.get("articleContent") or ""
    if not article_id or not title:
        return None
    body = _html_to_text(raw_content)
    content_kind = "official_article"
    if not body:
        images = _extract_images(raw_content)
        if not images:
            return None
        body = "\n".join(images)
        content_kind = "official_media"
    return CollectedAnnouncement(
        external_id=str(article_id),
        title=title,
        url=f"https://mc.kurogames.com/main/news/detail/{article_id}",
        body=body,
        content_kind=content_kind,
    )


def parse_kurobbs_wuwa_banners(payload: dict, entry_names: dict[str, str]) -> list[CollectedAnnouncement]:
    side_modules = payload.get("data", {}).get("contentJson", {}).get("sideModules") or []
    role_groups: dict[tuple[str, str], list[tuple[str, str, str]]] = {}
    weapon_groups: dict[str, list[str]] = {}
    for mod in side_modules:
        title = (mod.get("title") or "").strip()
        tabs = (mod.get("content") or {}).get("tabs") if isinstance(mod.get("content"), dict) else None
        if not isinstance(tabs, list):
            continue
        if title == "角色活动唤取":
            for tab in tabs:
                pool_name = (tab.get("name") or "").strip()
                dr = (tab.get("countDown") or {}).get("dateRange") or []
                if not pool_name or len(dr) != 2 or not dr[0] or not dr[1]:
                    continue
                imgs = tab.get("imgs") or []
                first_link = imgs[0].get("linkConfig") if imgs and isinstance(imgs[0], dict) else {}
                entry_id = str((first_link or {}).get("entryId") or "")
                post_url = (first_link or {}).get("linkUrl") or ""
                char_name = entry_names.get(entry_id, "")
                role_groups.setdefault((dr[0].strip(), dr[1].strip()), []).append((pool_name, char_name, post_url))
        elif title == "武器活动唤取":
            for tab in tabs:
                pool_name = (tab.get("name") or "").strip()
                dr = (tab.get("countDown") or {}).get("dateRange") or []
                if not pool_name or len(dr) != 2 or not dr[0]:
                    continue
                start_day = dr[0].strip()[:10]
                weapon_groups.setdefault(start_day, []).append(pool_name)

    items: list[CollectedAnnouncement] = []
    for (start_str, end_str), pools in role_groups.items():
        start_day = start_str[:10]
        end_day = end_str[:10]
        chars = list(dict.fromkeys(char for _, char, _ in pools if char))
        pool_desc = "、".join(f"{name}（{char}）" if char else name for name, char, _ in pools)
        weapons = list(dict.fromkeys(weapon_groups.get(start_day, [])))
        title = f"角色活动唤取 · {' / '.join(chars)}" if chars else f"角色活动唤取 · {' / '.join(p[0] for p in pools)}"
        url = next((u for _, _, u in pools if u.startswith("https://")), "https://wiki.kurobbs.com/mc/home")
        body_lines = [
            f"唤取时间：{start_str} ~ {end_str}",
            f"角色活动唤取：{pool_desc}",
        ]
        if weapons:
            body_lines.append(f"武器活动唤取：{'、'.join(weapons)}")
        items.append(CollectedAnnouncement(
            external_id=f"kurobbs-banner-{start_day}-{end_day}",
            title=title,
            url=url,
            body="\n".join(body_lines),
            content_kind="official_article",
        ))
    return items


async def _read_kurobbs_wuwa_banners(client: httpx.AsyncClient, result: CollectionResult) -> list[CollectedAnnouncement]:
    try:
        payload = await fetch_json(
            client, "POST", KUROBBS_WIKI_HOME_API, label="库街区鸣潮 Wiki 首页", headers=KUROBBS_WIKI_HEADERS,
        )
        side_modules = payload.get("data", {}).get("contentJson", {}).get("sideModules") or []
        if not isinstance(side_modules, list) or not side_modules:
            raise ArchiveUnavailable("库街区首页缺少模块")
        entry_ids: list[str] = []
        for mod in side_modules:
            if (mod.get("title") or "").strip() != "角色活动唤取":
                continue
            tabs = (mod.get("content") or {}).get("tabs") if isinstance(mod.get("content"), dict) else []
            for tab in tabs or []:
                imgs = tab.get("imgs") or []
                first_link = imgs[0].get("linkConfig") if imgs and isinstance(imgs[0], dict) else {}
                eid = str((first_link or {}).get("entryId") or "")
                if eid and eid not in entry_ids:
                    entry_ids.append(eid)
        entry_names: dict[str, str] = {}
        for eid in entry_ids:
            try:
                entry_payload = await fetch_json(
                    client, "POST", KUROBBS_WIKI_ENTRY_API, label="库街区鸣潮词条",
                    headers=KUROBBS_WIKI_HEADERS, data={"id": eid},
                )
                name = (entry_payload.get("data") or {}).get("name") or ""
                if name:
                    entry_names[eid] = name.strip()
                else:
                    result.components["wiki_entries"] = "partial"
            except SOURCE_ERRORS:
                result.components["wiki_entries"] = "partial"
        items = parse_kurobbs_wuwa_banners(payload, entry_names)
        result.components["wiki"] = "ok" if items else "nomatch"
        result.fetched += len(side_modules)
        return items
    except SOURCE_ERRORS:
        result.components["wiki"] = "failed"
        return []


SOURCE_ERRORS = (ArchiveUnavailable, httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError, IndexError)


async def read_wuwa_news() -> CollectionResult:
    result = CollectionResult()
    async with official_http_client() as client:
        try:
            menu = await fetch_json(client, "GET", f"{WUWA_JSON_BASE}/MainMenu.json", label="鸣潮官网公告列表", allow_list=True)
            rows = menu.get("article") if isinstance(menu, dict) else menu
            if not isinstance(rows, list) or not rows:
                raise ArchiveUnavailable("鸣潮公告列表缺失或为空")
            ids = list(dict.fromkeys(int(row["articleId"]) for row in rows if isinstance(row, dict)
                                     and str(row.get("articleId", "")).isdigit()))[:MAX_ITEMS]
            if not ids:
                raise ArchiveUnavailable("鸣潮公告列表缺少文章编号")
            result.fetched += len(ids)
            malformed = any(not isinstance(row, dict) or not str(row.get("articleId", "")).isdigit() for row in rows)
            for aid in ids:
                try:
                    article = await fetch_json(client, "GET", f"{WUWA_JSON_BASE}/article/{aid}.json", label="鸣潮官网公告")
                    parsed = parse_wuwa_article(article)
                    if parsed and parsed.external_id == str(aid):
                        result.items.append(parsed)
                except SOURCE_ERRORS:
                    continue
            result.components["official"] = ("ok" if not malformed and len(result.items) == len(ids)
                                             else "partial" if result.items else "failed")
        except SOURCE_ERRORS:
            result.components["official"] = "failed"
        result.items.extend(await _read_kurobbs_wuwa_banners(client, result))
    if not result.items:
        raise ArchiveUnavailable("鸣潮官网与库街区均未获得有效内容")
    return result
