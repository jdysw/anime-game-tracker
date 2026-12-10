import asyncio
from hashlib import sha256
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup

from workers.collectors.http_client import fetch_json, official_http_client
from workers.collectors.items import CollectedAnnouncement
from workers.collectors.official_pages import ArchiveUnavailable, article_text

MIHOYO_SOURCES = {
    "starrail": {
        "collector": "starrail", "source_key": "starrail-cn", "source_name": "星穹铁道国服官网",
        "game": "崩坏：星穹铁道", "source_url": "https://sr.mihoyo.com/news",
    },
    "zzz": {
        "collector": "zzz", "source_key": "zzz-cn", "source_name": "绝区零国服官网",
        "game": "绝区零", "source_url": "https://zzz.mihoyo.com/news",
    },
}
NEWSROOMS = {
    "starrail": ("https://act-api-takumi-static.mihoyo.com/content_v2_user/app/1963de8dc19e461c", (257, 258)),
    "zzz": ("https://api-takumi-static.mihoyo.com/content_v2_user/app/706fd13a87294881", (279, 280)),
}
PAGE_SIZE = 10
OFFICIAL_MEDIA = {"fastcdn.mihoyo.com", "webstatic.mihoyo.com", "upload-bbs.miyoushe.com"}


def article_snapshot(data, info_id, source_url, channels):
    if data["iInfoId"] != info_id or not {str(channel) for channel in channels}.intersection(data["sChanId"]):
        raise ValueError("官网公告编号或分类与请求不符")
    title = data["sTitle"].strip()
    url = source_url + "/" + str(info_id)
    soup = BeautifulSoup(data["sContent"], "html.parser")
    body = article_text(soup)
    kind = "official_article"
    if not body:
        images = [urljoin(url, image["src"]) for image in soup.select("img[src]")]
        body = "\n".join(dict.fromkeys(link for link in images if urlsplit(link).scheme == "https"
                                       and urlsplit(link).hostname in OFFICIAL_MEDIA))
        kind = "official_media"
    if not title or not body:
        raise ValueError("官网公告缺少标题或正文")
    return CollectedAnnouncement(
        external_id=sha256(str(info_id).encode()).hexdigest(),
        title=title, url=url, body=body, content_kind=kind,
    )


async def newsroom_data(client, endpoint, path, **parameters):
    result = await fetch_json(
        client,
        "GET",
        endpoint + path,
        label="国服官网公告接口",
        params={**parameters, "sLangKey": "zh-cn"},
    )
    if result.get("retcode") != 0 or not isinstance(result.get("data"), dict):
        raise ValueError("国服官网公告接口未返回有效数据")
    return result["data"]


async def read_mihoyo_news(game):
    source = MIHOYO_SOURCES[game]
    endpoint, channels = NEWSROOMS[game]
    try:
        async with official_http_client(timeout=15.0, headers={"Referer": source["source_url"]}) as client:
            ids = {}
            for channel in channels:
                listing = await newsroom_data(client, endpoint, "/getContentList",
                                               iChanId=channel, iPageSize=PAGE_SIZE, iPage=1)
                for row in listing["list"]:
                    if "概率公示" in row["sTitle"]:
                        continue
                    info_id = row["iInfoId"]
                    if type(info_id) is not int or info_id <= 0:
                        raise ValueError("国服公告列表返回无效编号")
                    ids[info_id] = None
            if not ids:
                raise ValueError("国服官网公告列表为空")
            snapshots = []
            for info_id in ids:
                await asyncio.sleep(1)
                detail = await newsroom_data(client, endpoint, "/getContent", iInfoId=info_id)
                snapshots.append(article_snapshot(detail, info_id, source["source_url"], channels))
            return snapshots
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise ArchiveUnavailable(f"{source['source_name']}返回的公告批次无法完整校验") from error
