import json
import re
from datetime import timedelta
from hashlib import sha256
from uuid import uuid4

from bs4 import BeautifulSoup
from crawlee import ConcurrencySettings
from crawlee.crawlers import BeautifulSoupCrawler
from crawlee.request_loaders import ThrottlingRequestManager
from crawlee.storage_clients import MemoryStorageClient
from crawlee.storages import RequestQueue

from workers.collectors.items import CollectedAnnouncement

NEWS_URL = "https://ak.hypergryph.com/news"
ARKNIGHTS_SOURCE = {
    "collector": "arknights", "source_key": "arknights-cn", "source_name": "明日方舟国服官网",
    "game": "明日方舟", "source_url": NEWS_URL,
}
ARTICLE_LIMIT = 6
ARTICLE_BODY = "div._0868052a"
FLIGHT_PUSH = "self.__next_f.push("


class ArchiveUnavailable(RuntimeError):
    pass


def page_property(soup: BeautifulSoup, name: str):
    marker = json.dumps(name) + ":"
    for script in soup.find_all("script"):
        raw = script.string or ""
        if not raw.startswith(FLIGHT_PUSH + "[1,") or not raw.endswith(")"):
            continue
        _, payload = json.loads(raw[len(FLIGHT_PUSH):-1])
        if marker not in payload:
            continue
        for line in payload.splitlines():
            _, _, document = line.partition(":")
            if not document.startswith('["$"') or marker not in document:
                continue
            component = json.loads(document)
            if len(component) == 4 and isinstance(component[3], dict) and name in component[3]:
                return component[3][name]
    raise ValueError(f"官网页面缺少 {name}，可能已改版")


def latest_ids(soup: BeautifulSoup) -> list[str]:
    rows = page_property(soup, "initialData")["LATEST"]["list"]
    if not rows:
        raise ValueError("官网公告列表为空")
    ids = list(dict.fromkeys(row["cid"] for row in rows))
    if any(not isinstance(cid, str) or not re.fullmatch(r"[0-9]+", cid) for cid in ids):
        raise ValueError("官网公告标识格式已变化")
    return ids[:ARTICLE_LIMIT]


def parse_article(soup: BeautifulSoup, cid: str) -> CollectedAnnouncement:
    data = page_property(soup, "articleData")
    if data["cid"] != cid:
        raise ValueError(f"官网返回的公告标识与请求不符: {cid}")

    article = soup.select_one(ARTICLE_BODY)
    if article is None:
        raise ValueError(f"官网公告缺少正文: {cid}")
    for tag in article.select("br, p, li, h1, h2, h3, h4, blockquote, tr"):
        tag.append("\n")
    body = "\n".join(line.strip() for line in article.get_text().splitlines() if line.strip())
    title = data["title"].strip()
    if not body or not title:
        raise ValueError(f"官网公告标题或正文为空: {cid}")
    return CollectedAnnouncement(
        external_id=sha256(cid.encode()).hexdigest(),
        title=title,
        url=f"{NEWS_URL}/{cid}",
        body=body,
        content_kind="official_article",
    )


async def read_arknights_news() -> list[CollectedAnnouncement]:
    items = {}
    failures = []
    ids = []
    storage = MemoryStorageClient()
    queues = []
    scope = uuid4().hex

    async def open_queue(alias="seed", **settings):
        # Crawlee caches memory queue wrappers by class and alias across runs in one process.
        queue = await RequestQueue.open(alias=f"arknights-{alias}-{scope}",
                                        **(settings | {"storage_client": storage}))
        queues.append(queue)
        return queue

    request_manager = ThrottlingRequestManager(
        inner=await open_queue(),
        domains=["ak.hypergryph.com"],
        request_manager_opener=open_queue,
        max_domain_stall=timedelta(minutes=1),
    )
    crawler = BeautifulSoupCrawler(
        max_request_retries=1,
        max_requests_per_crawl=1 + ARTICLE_LIMIT,
        concurrency_settings=ConcurrencySettings(max_concurrency=1, max_tasks_per_minute=12),
        respect_robots_txt_file=True,
        retry_on_blocked=False,
        storage_client=storage,
        request_manager=request_manager,
        configure_logging=False,
    )

    @crawler.router.default_handler
    async def crawl(context):
        url = context.request.url
        if context.request.loaded_url != url:
            raise ValueError(f"官网页面发生跳转: {url}")
        if url == NEWS_URL:
            ids.extend(latest_ids(context.soup))
            await context.add_requests([f"{NEWS_URL}/{cid}" for cid in ids])
        else:
            cid = url.rsplit("/", 1)[-1]
            items[cid] = parse_article(context.soup, cid)

    @crawler.failed_request_handler
    async def failed(context, error):
        failures.append(f"{context.request.url}: {error}")

    try:
        await crawler.run([NEWS_URL])
    finally:
        for queue in reversed(queues):
            await queue.drop()
    if failures or not ids or len(items) != len(ids):
        reason = "；".join(failures) or "请求未取得完整公告"
        raise ArchiveUnavailable(f"明日方舟官网采集失败（本批未归档）: {reason}")
    return [items[cid] for cid in ids]
