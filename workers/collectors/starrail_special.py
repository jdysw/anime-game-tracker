import asyncio
import json
import re
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from urllib.parse import unquote, urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.models import Announcement, AnnouncementRevision
from workers.collectors.http_client import fetch_text, official_http_client, request_with_retry
from workers.collectors.items import CollectedAnnouncement
from workers.collectors.official_pages import ArchiveUnavailable
from workers.ocr import _fetch_image, extract_image_urls, is_allowed_media_url
from workers.processors.proposals import announcement_reference_day
from workers.version_evidence import version_number

HOME = "https://sr.mihoyo.com/"
ORIGIN = "https://act.mihoyo.com"
TOPIC = r"/puzzle/hkrpg/(?:e\d{8}version_[A-Za-z0-9_]+|pz_[A-Za-z0-9_]+)"
CONFIG_LINK = re.compile(re.escape(ORIGIN) + rf"{TOPIC}/config\.[a-f0-9]+\.js")
PICTURE_DATES = re.compile(r"(?:跃迁|活动)时间[：:]?\s*(\d{4}/\d{1,2}/\d{1,2})[^\n]*?\s*[-~～至]\s*(\d{4}/\d{1,2}/\d{1,2})")
FULL_DATE_RE = re.compile(r"(20\d{2})[/-](\d{1,2})[/-](\d{1,2})")
SOURCE = {
    "collector": "starrail_special", "source_key": "starrail-cn-special",
    "source_name": "星穹铁道国服版本专题", "game": "崩坏：星穹铁道", "source_url": HOME,
}


def topic_url(value):
    try:
        url = urlsplit(value)
    except ValueError:
        return None
    match = re.fullmatch(rf"({TOPIC})(?:/index\.html|/)?", url.path)
    if url.scheme == "https" and url.netloc == "act.mihoyo.com" and match:
        return ORIGIN + match[1] + "/index.html?game_biz=hkrpg_cn"
    return None


def discover_topic_links(text):
    decoded = unquote(text.replace(r"\/", "/").replace(r"\u002F", "/"))
    links = re.findall(rf"https://act\.mihoyo\.com{TOPIC}(?=(?:/index\.html|[?'\s\"<>]|$))", decoded)
    return list(dict.fromkeys(url for value in links if (url := topic_url(value))))


async def resolve_qr_topic(client, value):
    for _ in range(3):
        if topic := topic_url(value):
            return topic
        url = urlsplit(value)
        if url.scheme != "https" or url.netloc != "mhyurl.cn" or not re.fullmatch(r"/[A-Za-z0-9]{2,40}", url.path):
            return None
        response = await request_with_retry(client, "GET", value, raise_for_status=False, follow_redirects=False)
        if not response.is_redirect or "location" not in response.headers:
            return None
        value = urljoin(value, response.headers["location"])
    return topic_url(value)


def decode_qr(url):
    import cv2
    import numpy as np

    image = cv2.imdecode(np.frombuffer(_fetch_image(url), dtype=np.uint8), cv2.IMREAD_COLOR)
    return cv2.QRCodeDetector().detectAndDecode(image)[0] if image is not None else ""


def _config_url(page, topic):
    base = topic.split("/index.html", 1)[0]
    soup = BeautifulSoup(page, "html.parser")
    for script in soup.select("script[src]"):
        src = urljoin(topic, script["src"])
        if re.fullmatch(re.escape(base) + r"/config\.[a-f0-9]+\.js", src):
            return src
    raise ArchiveUnavailable("星铁专题缺少配置文件")


def _is_stale_pool_entry(entry, version: str, observed_day: date) -> bool:
    raw_time = str(entry.get("time") or "")
    if not raw_time:
        return False
    time_version = version_number(raw_time)
    if time_version and time_version != version:
        return True
    lower = observed_day - timedelta(days=30)
    upper = observed_day + timedelta(days=120)
    for match in FULL_DATE_RE.finditer(raw_time):
        try:
            found = date(int(match[1]), int(match[2]), int(match[3]))
        except ValueError:
            continue
        if not (lower <= found <= upper):
            return True
    return False


def parse_topic(script, url, observed_day, *, expected_version=None, signal_url=None):
    match = re.search(r"window\.PUZZLE_CONFIG_[\w]+\s*=\s*(\{)", script)
    if not match:
        raise ArchiveUnavailable("星铁专题配置格式异常")
    try:
        config, _ = json.JSONDecoder().raw_decode(script[match.start(1):])
        info = config["baseInfo"]
        title = info["head"].get("seoTitle", "")
        version = version_number(title)
    except (ValueError, KeyError, TypeError) as error:
        raise ArchiveUnavailable("星铁专题缺少版本标题") from error
    if not version or (expected_version and version != expected_version) or "专题展示页" not in title:
        raise ArchiveUnavailable("星铁专题版本与发布信号不符")
    if "hkrpg_cn" not in info.get("bizList", []) and info.get("game_biz") != "hkrpg_cn":
        raise ArchiveUnavailable("星铁专题未声明国服内容")

    pools, pictures = [], []
    saw_pool_entries = 0
    stale_pool_entries = 0
    for node in config.get("h5", {}).get("nodes", []):
        for panel in node.get("options", {}).get("treeData", []):
            for entry in panel.get("pageData", {}).get("poolList", []):
                phase = re.match(r"第([一二])期", entry.get("name", ""))
                if not phase:
                    continue
                saw_pool_entries += 1
                if _is_stale_pool_entry(entry, version, observed_day):
                    stale_pool_entries += 1
                    continue
                phase_name = "上半" if phase[1] == "一" else "下半"
                picture = entry.get("pic", "")
                picture = picture if is_allowed_media_url(picture) else None
                for pool, field, target_type in (("role", "role", "角色"), ("weapon", "cone", "光锥")):
                    pool_title = entry.get(field, "").strip()
                    evidence = entry.get(field + "Info", "")
                    target = re.search(rf"限定\s*5\s*星{target_type}\s*「([^」]+)」", evidence)
                    if not pool_title or not target:
                        continue
                    name = re.split(r"[（(]", target[1], maxsplit=1)[0]
                    pools.append({"phase": phase_name, "pool": pool, "title": f"{pool_title} · {name}",
                                  "target": name, "picture": picture})
                if picture and picture not in pictures:
                    pictures.append(picture)
    if not pools and not (saw_pool_entries and stale_pool_entries == saw_pool_entries):
        raise ArchiveUnavailable("星铁专题没有可识别的活动跃迁")
    payload = {"version": version, "observed_day": observed_day.isoformat(), "pools": pools, "signal_url": signal_url}
    if stale_pool_entries:
        payload["stale_pool_entries_skipped"] = stale_pool_entries
    body = "\n".join([title, "专题跃迁：" + json.dumps(payload, ensure_ascii=False), *pictures])
    return CollectedAnnouncement(external_id=sha256(url.encode()).hexdigest(), title=title, url=url, body=body,
                                 content_kind="official_media" if pictures else "official_article")


def topic_payload(body):
    line = next((line for line in body.splitlines() if line.startswith("专题跃迁：")), "")
    return json.loads(line.removeprefix("专题跃迁：")) if line else {}


def picture_opening(text, observed):
    dates = set()
    for window in PICTURE_DATES.finditer(text or ""):
        try:
            start, end = [date(*map(int, value.split("/"))) for value in window.groups()]
        except ValueError:
            continue
        if observed <= start <= end <= observed + timedelta(days=65):
            dates.add(start.isoformat())
    return next(iter(dates)) if len(dates) == 1 else None


async def read_starrail_special(engine):
    today = datetime.now(timezone.utc).date()
    with Session(engine) as db:
        signals = db.scalars(select(AnnouncementRevision).join(Announcement).where(
            Announcement.source_key == "starrail-cn-bili",
            AnnouncementRevision.title.contains("专题展示页"),
            AnnouncementRevision.observed_at >= (today - timedelta(days=30)).isoformat(),
        ).order_by(AnnouncementRevision.id.desc()).limit(6)).all()
        stored = db.scalars(select(AnnouncementRevision).join(Announcement).where(
            Announcement.source_key == SOURCE["source_key"],
        ).order_by(AnnouncementRevision.id)).all()
    resolved = {topic_payload(row.body).get("signal_url"): row.url for row in stored}
    topics = {}
    seen_signals = set()
    async with official_http_client(timeout=15) as client:
        homepage_topics = []
        try:
            home = await fetch_text(client, "GET", HOME, label="星铁官网")
            homepage_topics.extend(discover_topic_links(home))
            if config := CONFIG_LINK.search(home):
                config_text = await fetch_text(client, "GET", config[0], label="星铁官网入口配置")
                homepage_topics.extend(discover_topic_links(config_text))
        except httpx.HTTPError:
            if not signals:
                raise
        for signal in signals:
            if signal.url in seen_signals or not (version := version_number(signal.title)):
                continue
            seen_signals.add(signal.url)
            topic = resolved.get(signal.url)
            if not topic:
                options = discover_topic_links(signal.body)
                for picture in extract_image_urls(signal.body)[:3]:
                    if options:
                        break
                    qr = await asyncio.to_thread(decode_qr, picture)
                    if qr and (result := await resolve_qr_topic(client, qr)):
                        options.append(result)
                topic = next(iter(options), None)
            if topic:
                topics[topic] = (version, announcement_reference_day(signal.body, signal.observed_at), signal.url)
        for url in homepage_topics:
            topics.setdefault(url, (None, today, None))
        results = []
        for url, (version, observed, signal) in list(topics.items())[:4]:
            try:
                page = await fetch_text(client, "GET", url, label="星铁专题")
                script = await fetch_text(client, "GET", _config_url(page, url), label="星铁专题配置")
                results.append(parse_topic(script, url, observed, expected_version=version, signal_url=signal))
            except (ArchiveUnavailable, httpx.HTTPError):
                if signal:
                    raise
        if signals and not any(topic_payload(row.body).get("signal_url") for row in results):
            raise ArchiveUnavailable("发现星铁专题发布动态，但未识别出对应专题入口")
        return results
