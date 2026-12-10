import json
import re
from hashlib import sha256
from urllib.parse import urljoin, urlsplit

from workers.collectors.items import CollectedAnnouncement
from workers.collectors.official_pages import article_text, read_official_pages

HOME_URL = "https://endfield.hypergryph.com/"
ARTICLE_LIMIT = 8
ENDFIELD_SOURCE = {
    "collector": "endfield", "source_key": "endfield-cn", "source_name": "明日方舟：终末地国服官网",
    "game": "明日方舟：终末地", "source_url": HOME_URL,
}


def article_urls(soup):
    homepage = dict.fromkeys(
        tag["href"] for tag in soup.select("a[href]") if re.fullmatch(r"/news/[0-9]+", tag["href"])
    )
    notices = {}
    maintenance = {}
    for tag in soup.find_all("script"):
        raw = tag.string or ""
        if '"bulletins"' not in raw.replace(r'\"', '"'):
            continue
        match = re.fullmatch(r"self\.__next_f\.push\((.*)\)", raw, re.DOTALL)
        if not match:
            continue
        try:
            fragment = json.loads(match[1])[1]
        except (ValueError, IndexError, TypeError):
            continue
        if not isinstance(fragment, str):
            continue
        for line in fragment.splitlines():
            if '"bulletins":' not in line:
                continue
            try:
                data = json.loads(line.partition(":")[2])[3]["value"]["bulletins"]
            except (ValueError, KeyError, IndexError, TypeError):
                continue
            for entry in data:
                if (isinstance(entry, dict) and entry.get("tab") == "notices"
                        and re.fullmatch(r"[0-9]+", str(entry.get("cid", "")))):
                    path, title = f"/news/{entry['cid']}", str(entry.get("title", ""))
                    if re.search(r"特许寻访|重构寻访|重构申领|武库申领|申领", title):
                        notices[path] = None
                    if "版本更新维护" in title:
                        maintenance[path] = None
    paths = dict.fromkeys([*list(maintenance)[:1], *list(notices)[:4], *homepage])
    if not paths:
        raise ValueError("官网首页缺少公告链接")
    return [urljoin(HOME_URL, path) for path in list(paths)[:ARTICLE_LIMIT]]


def parse_article(soup, url):
    canonical = soup.select_one('meta[property="og:url"]')
    if canonical is None or canonical.get("content") != url:
        raise ValueError("官网详情的原始地址与请求不符")
    heading = soup.select_one('meta[property="og:title"]')
    title = (heading.get("content", "") if heading else "").removesuffix(" | 明日方舟：终末地").strip()
    article = soup.select_one('div[class*="NoticeDetail_content__"]')
    body = article_text(article) if article is not None else ""
    content_kind = "official_article"
    if not body and article is not None:
        images = list(dict.fromkeys(urljoin(url, image["src"]) for image in article.select("img[src]")))
        images = [link for link in images if urlsplit(link).scheme == "https"
                  and urlsplit(link).hostname in ("web.hycdn.cn", "endfield.hypergryph.com")]
        if images:
            body = "\n".join(images)
            content_kind = "official_media"
    if not title or not body:
        raise ValueError("官网公告缺少标题或正文")
    cid = url.rsplit("/", 1)[-1]
    return CollectedAnnouncement(
        external_id=sha256(cid.encode()).hexdigest(), title=title, url=url,
        body=body, content_kind=content_kind,
    )


async def read_endfield_news():
    return await read_official_pages(
        HOME_URL, ENDFIELD_SOURCE["source_name"], article_urls, parse_article, ARTICLE_LIMIT,
    )
