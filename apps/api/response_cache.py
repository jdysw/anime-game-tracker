import hashlib
import logging
import os
from collections.abc import Iterable

import redis

VERSION_KEY = "tracker:public:v"
_CLIENT = None
_CLIENT_URL: str | None = None
_OVERRIDE_CLIENT = None


def set_cache_client(client) -> None:
    """Inject a custom Redis-compatible client (primarily for tests)."""
    global _OVERRIDE_CLIENT
    _OVERRIDE_CLIENT = client


def _get_client():
    global _CLIENT, _CLIENT_URL
    if _OVERRIDE_CLIENT is not None:
        return _OVERRIDE_CLIENT
    url = os.getenv("TRACKER_CACHE_REDIS_URL", "").strip()
    if not url:
        return None
    if _CLIENT is None or _CLIENT_URL != url:
        _CLIENT = redis.Redis.from_url(
            url,
            socket_connect_timeout=0.3,
            socket_timeout=0.3,
            decode_responses=False,
        )
        _CLIENT_URL = url
    return _CLIENT


def cache_enabled() -> bool:
    return _get_client() is not None


def _current_version(client) -> str:
    raw = client.get(VERSION_KEY)
    if raw is None:
        return "0"
    return raw.decode("ascii") if isinstance(raw, bytes) else str(raw)


def _cache_key(version: str, path: str, query_items: Iterable[tuple[str, str]]) -> str:
    canonical = "&".join(f"{k}={v}" for k, v in sorted(query_items))
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]
    return f"tracker:public:v{version}:{path}:{digest}"


def get_cached_response(path: str, query_items: Iterable[tuple[str, str]]) -> bytes | None:
    client = _get_client()
    if client is None:
        return None
    try:
        version = _current_version(client)
        payload = client.get(_cache_key(version, path, query_items))
        if payload is None:
            return None
        return payload if isinstance(payload, bytes) else str(payload).encode("utf-8")
    except Exception:
        logging.getLogger(__name__).warning("Redis cache read failed for %s", path, exc_info=True)
        return None


def set_cached_response(path: str, query_items: Iterable[tuple[str, str]], body: bytes, ttl: int) -> None:
    client = _get_client()
    if client is None or ttl <= 0:
        return
    try:
        version = _current_version(client)
        client.setex(_cache_key(version, path, query_items), ttl, body)
    except Exception:
        logging.getLogger(__name__).warning("Redis cache write failed for %s", path, exc_info=True)


def bump_public_cache_version() -> int | None:
    client = _get_client()
    if client is None:
        return None
    try:
        return int(client.incr(VERSION_KEY))
    except Exception:
        logging.getLogger(__name__).warning("Redis cache version bump failed", exc_info=True)
        return None
