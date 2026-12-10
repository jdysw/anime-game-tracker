import asyncio

import httpx

from workers.collectors.official_pages import ArchiveUnavailable

DEFAULT_TIMEOUT = httpx.Timeout(20.0, connect=10.0)
DEFAULT_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
RETRYABLE_STATUS_CODES = frozenset({408, 429, 500, 502, 503, 504})
# Leave extended recovery to the outer collection task.
DEFAULT_REQUEST_RETRIES = 1


def official_http_client(
    *,
    timeout: float | httpx.Timeout = DEFAULT_TIMEOUT,
    headers: dict[str, str] | None = None,
    follow_redirects: bool = False,
) -> httpx.AsyncClient:
    merged_headers = {"User-Agent": DEFAULT_USER_AGENT}
    if headers:
        merged_headers.update(headers)
    # Intentionally omit `transport=` so pytest monkeypatches of `httpx.AsyncClient(transport=...)` work.
    return httpx.AsyncClient(
        timeout=timeout,
        headers=merged_headers,
        follow_redirects=follow_redirects,
    )


async def request_with_retry(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    label: str = "官方接口",
    retries: int = DEFAULT_REQUEST_RETRIES,
    backoff: float = 0.5,
    raise_for_status: bool = True,
    **kwargs,
) -> httpx.Response:
    for attempt in range(retries + 1):
        try:
            response = await client.request(method, url, **kwargs)
        except httpx.TransportError:
            if attempt >= retries:
                raise
            await asyncio.sleep(backoff * (2 ** attempt))
            continue
        if response.status_code in RETRYABLE_STATUS_CODES and attempt < retries:
            await asyncio.sleep(backoff * (2 ** attempt))
            continue
        if raise_for_status:
            response.raise_for_status()
        return response
    raise ArchiveUnavailable(f"{label}请求失败")


def read_json_payload(response: httpx.Response, label: str, *, allow_list: bool = False) -> dict | list:
    try:
        payload = response.json()
    except ValueError as exc:
        raise ArchiveUnavailable(f"{label}返回非有效 JSON") from exc
    expected = (dict, list) if allow_list else dict
    if not isinstance(payload, expected):
        raise ArchiveUnavailable(f"{label}响应结构异常")
    return payload


async def fetch_json(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    label: str = "官方接口",
    retries: int = DEFAULT_REQUEST_RETRIES,
    backoff: float = 0.5,
    allow_list: bool = False,
    **kwargs,
) -> dict | list:
    response = await request_with_retry(
        client, method, url, label=label, retries=retries, backoff=backoff, **kwargs,
    )
    return read_json_payload(response, label, allow_list=allow_list)


async def fetch_text(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    label: str = "官方页面",
    retries: int = DEFAULT_REQUEST_RETRIES,
    backoff: float = 0.5,
    **kwargs,
) -> str:
    response = await request_with_retry(
        client, method, url, label=label, retries=retries, backoff=backoff, **kwargs,
    )
    return response.text
