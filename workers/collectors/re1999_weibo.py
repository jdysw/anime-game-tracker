import logging
import re
from datetime import datetime
from hashlib import sha256

import httpx
from bs4 import BeautifulSoup

from workers.collectors.http_client import fetch_text, official_http_client, request_with_retry
from workers.collectors.items import CollectedAnnouncement
from workers.collectors.official_pages import ArchiveUnavailable

SINA = "https://www.sina.cn"
AUTHOR_URL = SINA + "/media/7600886366"
AUTHOR_CERTIFICATION = "重返未来：1999官方微博"
RE1999_WEIBO_SOURCE = {
    "collector": "re1999_weibo",
    "source_key": "re1999-cn-weibo",
    "source_name": AUTHOR_CERTIFICATION,
    "game": "重返未来：1999",
    "source_url": AUTHOR_URL,
}
ARTICLE_PATH = re.compile(r"/news/detail/[0-9]+\.html")
LEADING_TAGS = re.compile(r"^(?:\s*#[^#\n]+#\s*)+")
logger = logging.getLogger(__name__)


def parse_weibo_links(page: str, certification=AUTHOR_CERTIFICATION, *, limit=16) -> list[str]:
    soup = BeautifulSoup(page, "html.parser")
    if certification not in soup.get_text(" ", strip=True):
        raise ArchiveUnavailable("无法确认新浪来源的官方账号认证")
    paths = dict.fromkeys(
        link["href"] for link in soup.find_all("a", href=True) if ARTICLE_PATH.fullmatch(link["href"])
    )
    if not paths:
        raise ArchiveUnavailable("新浪官方账号列表缺少文章链接")
    return [SINA + path for path in list(paths)[:limit]]


def parse_weibo_article(url: str, page: str, certification=AUTHOR_CERTIFICATION) -> CollectedAnnouncement:
    soup = BeautifulSoup(page, "html.parser")
    meta = soup.select_one(".user-meta")
    stamp = meta.select_one(".pub-time") if meta else None
    content = soup.select_one("article.article-content > p")
    if stamp is None or content is None or certification not in meta.get_text(" ", strip=True):
        raise ArchiveUnavailable("新浪公告缺少认证、发布时间或正文")
    try:
        published = datetime.strptime(stamp.get_text(strip=True), "%y-%m-%d %H:%M")
    except ValueError as exc:
        raise ArchiveUnavailable("新浪公告发布时间格式已变化") from exc
    for br in content.find_all("br"):
        br.replace_with("\n")
    lines = [line.strip(" \t\r\u200b") for line in content.get_text().splitlines()]
    lines = [line for line in lines if line]
    title = next((caption for line in lines if (caption := LEADING_TAGS.sub("", line))), "")
    if not title:
        raise ArchiveUnavailable("新浪公告正文为空")
    return CollectedAnnouncement(
        # Match the original manual import, which used the URL as the RSS GUID.
        external_id=sha256(url.encode()).hexdigest(),
        title=title,
        url=url,
        body="\n".join([published.strftime("%Y-%m-%d %H:%M"), *lines]),
        content_kind="official_article",
    )


async def read_official_weibo(author_url: str, certification: str, *, limit=16,
                              article_url: str | None = None,
                              skipped_articles: list[dict] | None = None) -> list[CollectedAnnouncement]:
    if article_url is not None and not (
        article_url.startswith(SINA) and ARTICLE_PATH.fullmatch(article_url.removeprefix(SINA))
    ):
        raise ValueError("只接受新浪官方微博的文章链接")
    async with official_http_client(timeout=15.0, follow_redirects=False) as client:
        if article_url is None:
            listing_text = await fetch_text(client, "GET", author_url, label="新浪官方账号列表")
            urls = parse_weibo_links(listing_text, certification, limit=limit)
        else:
            urls = [article_url]
        items = {}
        redirect_error = None
        for url in urls:
            article = await request_with_retry(
                client, "GET", url, label="新浪官方公告", raise_for_status=False,
            )
            if article.is_redirect:
                target = article.next_request.url if article.next_request else None
                if target and target.scheme == "https" and target.netloc == b"www.sina.cn" and (
                    ARTICLE_PATH.fullmatch(target.path) and target != article.url
                ):
                    redirected = await request_with_retry(
                        client, "GET", str(target), label="新浪官方公告重定向", raise_for_status=False,
                    )
                    if redirected.is_success:
                        article = redirected
            try:
                article.raise_for_status()
            except httpx.HTTPStatusError as exc:
                if article_url is not None or not exc.response.is_redirect:
                    raise
                redirect_error = exc
                if skipped_articles is not None:
                    skipped_articles.append({"url": url, "reason": f"HTTP {article.status_code}"})
                logger.warning("Skipped redirected Sina article %s (HTTP %s)", url, article.status_code)
                continue
            try:
                canonical_url = SINA + article.url.path
                item = parse_weibo_article(canonical_url, article.text, certification)
                items.setdefault(item.external_id, item)
            except ArchiveUnavailable as exc:
                if skipped_articles is not None:
                    skipped_articles.append({"url": url, "reason": str(exc)})
                logger.warning("Skipped Sina article %s: %s", url, exc)
        if not items:
            if redirect_error is not None:
                raise redirect_error
            raise ArchiveUnavailable("新浪列表中的公告均无法解析")
    return list(items.values())


async def read_re1999_weibo(*, article_url: str | None = None,
                          skipped_articles: list[dict] | None = None) -> list[CollectedAnnouncement]:
    return await read_official_weibo(AUTHOR_URL, AUTHOR_CERTIFICATION, article_url=article_url,
                                     skipped_articles=skipped_articles)
