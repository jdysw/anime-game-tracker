import re
import unicodedata
from datetime import datetime

import httpx
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from apps.api.db import make_engine
from apps.api.models import Announcement, AnnouncementRevision
from workers.collectors.genshin import GENSHIN_SOURCE, normalize_ann_html

CMS = "https://act-api-takumi-static.mihoyo.com/content_v2_user/app/16471662a82d418a"
WEB_NEWS = GENSHIN_SOURCE["source_url"]
CHANNELS = (719, 721)
TIMESTAMP = re.compile(r"(20\d{2})[/-](\d{1,2})[/-](\d{1,2})\s+(\d{1,2}):(\d{2})")


def title_key(title):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", title).removeprefix("《原神》")).rstrip("!。")


def same_notice(left, right):
    a, b = title_key(left), title_key(right)
    if a and a == b:
        return True
    names = re.findall(r"「([^」]+)」", a)
    other = re.findall(r"「([^」]+)」", b)
    return bool(names and other and names[0] == other[0] and "祈愿" in a and "祈愿" in b
                and (len(names) == 1 or len(other) == 1 or set(names[1:]) & set(other[1:])))


def time_points(body):
    points = []
    for fields in TIMESTAMP.findall(unicodedata.normalize("NFKC", body)):
        try:
            points.append(datetime(*map(int, fields)).isoformat(timespec="minutes"))
        except ValueError:
            continue
    return points


def select_official_url(title, body, entries, detail):
    points = time_points(body)
    if not points:
        return None
    start = points[0]
    matches = set()
    for entry in entries:
        info_id = entry.get("iInfoId")
        if type(info_id) is not int or info_id <= 0 or not same_notice(title, entry.get("sTitle") or ""):
            continue
        article = detail(info_id)
        if article.get("iInfoId") != info_id or not same_notice(title, article.get("sTitle") or ""):
            continue
        explicit = time_points(normalize_ann_html(article.get("sContent") or ""))
        published = (article.get("dtStartTime") or "").replace(" ", "T")[:16]
        # Some official banner pages show the time in their poster only.
        if start in explicit or (not explicit and published == start):
            matches.add(info_id)
    if len(matches) == 1:
        return WEB_NEWS + "/detail/" + str(matches.pop())
    return None


def cms_data(client, path, **parameters):
    response = client.get(CMS + path, params={"iAppId": 43, "sLangKey": "zh-cn", **parameters})
    response.raise_for_status()
    payload = response.json()
    if payload.get("retcode") != 0 or not isinstance(payload.get("data"), dict):
        raise ValueError("原神官网新闻接口返回无效数据")
    return payload["data"]


def sync_genshin_links(engine):
    latest = select(func.max(AnnouncementRevision.id)).group_by(AnnouncementRevision.announcement_id)
    with Session(engine) as db:
        missing = db.execute(select(
            Announcement.id, AnnouncementRevision.title, AnnouncementRevision.body,
        ).join(AnnouncementRevision).where(
            Announcement.source_key == "genshin-cn", Announcement.official_url.is_(None),
            AnnouncementRevision.id.in_(latest), AnnouncementRevision.content_kind == "official_article",
        ).order_by(AnnouncementRevision.id.desc()).limit(60)).all()
    if not missing:
        return {"checked": 0, "linked": 0}
    found = {}
    with httpx.Client(timeout=12, headers={"Referer": WEB_NEWS}) as client:
        entries = {}
        for channel in CHANNELS:
            result = cms_data(client, "/getContentList", iChanId=channel, iPageSize=40, iPage=1)
            for entry in result["list"]:
                entries[entry["iInfoId"]] = entry
        cache = {}

        def detail(info_id):
            if info_id not in cache:
                cache[info_id] = cms_data(client, "/getContent", iInfoId=info_id)
            return cache[info_id]

        for identifier, title, body in missing:
            url = select_official_url(title, body, entries.values(), detail)
            if url:
                found[identifier] = url
    count = 0
    with Session(engine) as db, db.begin():
        for identifier, url in found.items():
            count += db.execute(update(Announcement).where(
                Announcement.id == identifier, Announcement.official_url.is_(None),
            ).values(official_url=url)).rowcount
    return {"checked": len(missing), "linked": count}


if __name__ == "__main__":
    engine = make_engine()
    try:
        print(sync_genshin_links(engine))
    finally:
        engine.dispose()
