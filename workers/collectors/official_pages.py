from datetime import timedelta
from urllib.parse import urlsplit
from uuid import uuid4

from crawlee import ConcurrencySettings
from crawlee.crawlers import BeautifulSoupCrawler
from crawlee.request_loaders import ThrottlingRequestManager
from crawlee.storage_clients import MemoryStorageClient
from crawlee.storages import RequestQueue


class ArchiveUnavailable(RuntimeError):
    pass


class PageUnavailable(ArchiveUnavailable):
    """The public page did not return usable content. Avoid immediate retries."""


def article_text(article):
    for tag in article.select("br, p, li, h1, h2, h3, h4, blockquote, tr"):
        tag.append("\n")
    return "\n".join(line.strip() for line in article.get_text().splitlines() if line.strip())


async def read_official_pages(list_url, label, article_urls, parse_article, limit):
    items = {}
    failures = []
    urls = []
    storage = MemoryStorageClient()
    queues = []
    scope = uuid4().hex

    async def open_queue(alias="seed", **settings):
        # Crawlee shares memory queue wrappers by class and alias across runs.
        queue = await RequestQueue.open(alias=f"official-{alias}-{scope}",
                                        **(settings | {"storage_client": storage}))
        queues.append(queue)
        return queue

    request_manager = ThrottlingRequestManager(
        inner=await open_queue(),
        domains=[urlsplit(list_url).hostname],
        request_manager_opener=open_queue,
        max_domain_stall=timedelta(minutes=1),
    )
    crawler = BeautifulSoupCrawler(
        max_request_retries=1,
        max_requests_per_crawl=1 + limit,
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
        if url == list_url:
            urls.extend(article_urls(context.soup))
            await context.add_requests(urls)
        else:
            items[url] = parse_article(context.soup, url)

    @crawler.failed_request_handler
    async def failed(context, error):
        failures.append(f"{context.request.url}: {error}")

    try:
        await crawler.run([list_url])
    finally:
        for queue in reversed(queues):
            await queue.drop()
    if failures or not urls or len(items) != len(urls):
        reason = "；".join(failures) or "请求未取得完整公告"
        raise ArchiveUnavailable(f"{label}采集失败（本批未归档）: {reason}")
    return [items[url] for url in urls]
