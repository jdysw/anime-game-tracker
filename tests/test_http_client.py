import asyncio

import httpx
import pytest

from workers.collectors.http_client import (
    fetch_json,
    official_http_client,
    read_json_payload,
    request_with_retry,
)
from workers.collectors.official_pages import ArchiveUnavailable


def test_request_with_retry_recovers_from_transient_transport_and_503(monkeypatch):
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ReadTimeout("timed out", request=request)
        if calls == 2:
            return httpx.Response(503, text="busy")
        return httpx.Response(200, json={"ok": True})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: real_client(
        transport=httpx.MockTransport(handler), **kwargs,
    ))

    async def noop_sleep(_):
        return None

    monkeypatch.setattr("workers.collectors.http_client.asyncio.sleep", noop_sleep)

    async def run():
        async with official_http_client() as client:
            return await fetch_json(client, "GET", "https://example.test/api", label="测试接口", retries=2, backoff=0.01)

    assert asyncio.run(run()) == {"ok": True}
    assert calls == 3


@pytest.mark.parametrize("status_code", [404, 412])
def test_request_with_retry_does_not_retry_non_retryable_status(monkeypatch, status_code):
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status_code, text="blocked")

    real_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: real_client(
        transport=httpx.MockTransport(handler), **kwargs,
    ))

    async def run():
        async with official_http_client() as client:
            return await request_with_retry(client, "GET", "https://example.test/api", label="测试接口")

    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(run())
    assert calls == 1


def test_read_json_payload_validates_json_and_structure():
    bad_json = httpx.Response(200, text="<html>error</html>")
    with pytest.raises(ArchiveUnavailable, match="非有效 JSON"):
        read_json_payload(bad_json, "测试接口")

    list_json = httpx.Response(200, json=[{"id": 1}])
    with pytest.raises(ArchiveUnavailable, match="响应结构异常"):
        read_json_payload(list_json, "测试接口")

    assert read_json_payload(list_json, "测试列表", allow_list=True) == [{"id": 1}]


def test_raw_response_still_retries_transient_status():
    codes = iter([503, 302])
    async def run():
        transport = httpx.MockTransport(lambda request: httpx.Response(next(codes)))
        async with httpx.AsyncClient(transport=transport) as client:
            return await request_with_retry(client, "GET", "https://example.test",
                                            raise_for_status=False, backoff=0)
    assert asyncio.run(run()).status_code == 302
