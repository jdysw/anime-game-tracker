import asyncio
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup

USER_AGENT = "Mozilla/5.0 (compatible; AnimeGameTracker/1.0)"
REQUEST_DELAY_SECONDS = 2.5
REQUEST_TIMEOUT_SECONDS = 15.0
RETRY_BACKOFF_SECONDS = 1.0
MAX_REQUEST_RETRIES = 1
NON_RETRYABLE_STATUSES = frozenset({401, 403, 404, 405, 429})


class ArchiveUnavailable(RuntimeError):
    pass


class PageUnavailable(ArchiveUnavailable):
    """The public page did not return usable content. Avoid immediate retries."""


def article_text(article):
    for tag in article.select("br, p, li, h1, h2, h3, h4, blockquote, tr"):
        tag.append("\n")
    return "\n".join(line.strip() for line in article.get_text().splitlines() if line.strip())


async def _load_robots(client: httpx.AsyncClient, list_url: str) -> RobotFileParser:
    parser = RobotFileParser()
    parts = urlsplit(list_url)
    robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
    try:
        response = await client.get(robots_url)
    except httpx.HTTPError:
        parser.parse([])
        return parser
    if response.status_code == 200:
        parser.parse(response.text.splitlines())
    else:
        parser.parse([])
    return parser


async def _fetch_soup(client: httpx.AsyncClient, url: str) -> BeautifulSoup:
    last_error: Exception | None = None
    for attempt in range(MAX_REQUEST_RETRIES + 1):
        try:
            response = await client.get(url)
            if str(response.url) != url:
                raise ValueError(f"官网页面发生跳转: {url}")
            response.raise_for_status()
            return BeautifulSoup(response.text, "html.parser")
        except httpx.HTTPStatusError as exc:
            last_error = exc
            if exc.response.status_code in NON_RETRYABLE_STATUSES or attempt >= MAX_REQUEST_RETRIES:
                raise
            if RETRY_BACKOFF_SECONDS > 0:
                await asyncio.sleep(RETRY_BACKOFF_SECONDS)
        except httpx.HTTPError as exc:
            last_error = exc
            if attempt >= MAX_REQUEST_RETRIES:
                raise
            if RETRY_BACKOFF_SECONDS > 0:
                await asyncio.sleep(RETRY_BACKOFF_SECONDS)
    assert last_error is not None
    raise last_error


async def read_official_pages(list_url, label, article_urls, parse_article, limit):
    items = {}
    failures = []
    urls = []

    async with httpx.AsyncClient(
        follow_redirects=True,
        timeout=REQUEST_TIMEOUT_SECONDS,
        headers={"User-Agent": USER_AGENT},
    ) as client:
        robots = await _load_robots(client, list_url)

        if not robots.can_fetch(USER_AGENT, list_url):
            failures.append(f"{list_url}: robots.txt disallowed")
        else:
            try:
                list_soup = await _fetch_soup(client, list_url)
                urls = list(dict.fromkeys(article_urls(list_soup)))[:limit]
            except Exception as exc:
                failures.append(f"{list_url}: {exc}")

        for url in urls:
            if REQUEST_DELAY_SECONDS > 0:
                await asyncio.sleep(REQUEST_DELAY_SECONDS)
            if not robots.can_fetch(USER_AGENT, url):
                failures.append(f"{url}: robots.txt disallowed")
                continue
            try:
                soup = await _fetch_soup(client, url)
                items[url] = parse_article(soup, url)
            except Exception as exc:
                failures.append(f"{url}: {exc}")

    if failures or not urls or len(items) != len(urls):
        reason = "；".join(failures) or "请求未取得完整公告"
        raise ArchiveUnavailable(f"{label}采集失败（本批未归档）: {reason}")
    return [items[url] for url in urls]
