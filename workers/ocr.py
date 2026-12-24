import argparse
import gc
import io
import ipaddress
import json
import re
import socket
from datetime import datetime, timedelta, timezone
from time import monotonic
from urllib.parse import urljoin, urlparse

import httpx
from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from apps.api.db import make_engine
from apps.api.models import Announcement, AnnouncementRevision, EventProposalBatch
from apps.api.time_utils import format_utc_iso, utc_now_iso

EXTRACTOR = "media-ocr-v1"
MODEL = "rapidocr-onnxruntime"
MAX_IMAGE_BYTES = 15 * 1024 * 1024
MAX_IMAGES_PER_PASS = 6
OCR_TILE_HEIGHT = 1280
OCR_TILE_OVERLAP = 192
ATTEMPTED_IMAGES = "__attempted_this_round__"
MAX_IMAGE_WIDTH = 1600
MAX_IMAGE_PIXELS = 16_000_000
MAX_IMAGE_SIDE = 12_000
MAX_REDIRECTS = 3
MAX_OCR_ATTEMPTS = 4
IMAGE_FETCH_SECONDS = 25
ALLOWED_HOST_SUFFIXES = (
    ".hycdn.cn",
    ".hypergryph.com",
    ".mihoyo.com",
    ".hoyoverse.com",
    ".miyoushe.com",
    ".kurogame.com",
    ".kurogames.com",
    ".bluepoch.com",
    ".wanmei.com",
    ".hdslb.com",
)
IMAGE_EXT = re.compile(r"\.(?:png|jpe?g|webp)(?:\?|$)", re.IGNORECASE)
POSTER_TIME_LINE = re.compile(
    r"TIME\s*(0?[1-9]|1[0-2])月(0?[1-9]|[12]\d|3[01])日"
    r"(?:版本更新|更新维护|维护|更新)后\s*[-~～至]\s*"
    r"(0?[1-9]|1[0-2])月(0?[1-9]|[12]\d|3[01])日"
    r"(?:[01]?\d|2[0-3])[:：][0-5]\d"
)


class InvalidMedia(ValueError):
    pass


def is_allowed_media_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError:
        return False
    if parsed.scheme != "https" or not host or port not in (None, 443) or parsed.username or parsed.password:
        return False
    if not any(host == suffix.lstrip(".") or host.endswith(suffix) for suffix in ALLOWED_HOST_SUFFIXES):
        return False
    return bool(IMAGE_EXT.search(parsed.path))


def extract_image_urls(body: str) -> list[str]:
    urls = []
    for raw in body.splitlines():
        line = raw.strip()
        if line and is_allowed_media_url(line) and line not in urls:
            urls.append(line)
    return urls


def _public_media_address(host: str) -> str:
    addresses = [
        ipaddress.ip_address(info[4][0])
        for info in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    ]
    if not addresses or any(
        not address.is_global or address.is_multicast or address.is_reserved
        for address in addresses
    ):
        raise InvalidMedia("图片地址必须解析到公网单播地址")
    return str(min(addresses, key=lambda address: address.version))


def _fetch_image(url: str) -> bytes:
    deadline = monotonic() + IMAGE_FETCH_SECONDS
    with httpx.Client(timeout=5.0, trust_env=False, limits=httpx.Limits(max_keepalive_connections=0)) as client:
        for _ in range(MAX_REDIRECTS + 1):
            if not is_allowed_media_url(url):
                raise InvalidMedia("图片来源不在允许范围")
            target = httpx.URL(url)
            host = target.host
            # Connect to the checked IP while retaining TLS verification for the allowlisted hostname.
            pinned = target.copy_with(host=_public_media_address(host))
            if monotonic() >= deadline:
                raise TimeoutError("图片下载超时")
            with client.stream("GET", pinned, headers={"Host": host, "Accept-Encoding": "identity"},
                               extensions={"sni_hostname": host}) as response:
                if response.is_redirect and (location := response.headers.get("location")):
                    url = urljoin(url, location)
                    continue
                response.raise_for_status()
                if response.headers.get("content-encoding", "identity").lower() != "identity":
                    raise InvalidMedia("不接受额外压缩的图片响应")
                length = response.headers.get("content-length", "")
                if length.isdecimal() and int(length) > MAX_IMAGE_BYTES:
                    raise InvalidMedia("图片体积超过 15MB 限制")
                body = bytearray()
                for chunk in response.iter_raw(chunk_size=64 * 1024):
                    if monotonic() >= deadline:
                        raise TimeoutError("图片下载超时")
                    if len(body) + len(chunk) > MAX_IMAGE_BYTES:
                        raise InvalidMedia("图片体积超过 15MB 限制")
                    body.extend(chunk)
                return bytes(body)
    raise InvalidMedia("图片跳转次数超限")


def _decode_image(raw: bytes):
    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(io.BytesIO(raw), formats=["PNG", "JPEG", "WEBP"]) as loaded:
            width, height = loaded.size
            if max(width, height) > MAX_IMAGE_SIDE or width * height > MAX_IMAGE_PIXELS:
                raise InvalidMedia("图片像素或尺寸超限")
            loaded.thumbnail((MAX_IMAGE_WIDTH, MAX_IMAGE_SIDE))
            return loaded.convert("RGB")
    except (UnidentifiedImageError, Image.DecompressionBombError) as error:
        raise InvalidMedia("图片无法安全解码") from error


_OCR_ENGINE = None


def _default_recognizer():
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        from rapidocr_onnxruntime import RapidOCR

        _OCR_ENGINE = RapidOCR()
    engine = _OCR_ENGINE

    def recognize(raw: bytes) -> str:
        return recognize_image_tiles(_decode_image(raw), engine)

    return recognize


def recognize_image_tiles(image, engine):
    width, height = image.size
    step = OCR_TILE_HEIGHT - OCR_TILE_OVERLAP
    lines = []
    for top in range(0, height, step):
        bottom = min(top + OCR_TILE_HEIGHT, height)
        result, _ = engine(image.crop((0, top, width, bottom)))
        for box, text, score in result or ():
            if score < 0.55 or not text or not text.strip():
                continue
            center = sum(point[1] for point in box) / len(box) + top
            if ((top and center < top + OCR_TILE_OVERLAP / 2)
                    or (bottom < height and center >= bottom - OCR_TILE_OVERLAP / 2)):
                continue
            text = text.strip()
            if text.startswith("TIME") and "月" in text and "后" in text and not POSTER_TIME_LINE.fullmatch(text):
                text = reread_poster_time(image, box, top, engine) or text
            lines.append(text)
        if bottom == height:
            break
    return "\n".join(lines)


def reread_poster_time(image, box, top, engine):
    from PIL import Image, ImageOps

    left = int(min(point[0] for point in box))
    right = int(max(point[0] for point in box))
    upper = top + int(min(point[1] for point in box))
    lower = top + int(max(point[1] for point in box))
    if right <= left or lower <= upper:
        return None
    readings = set()
    for left_pad, right_pad, top_pad, bottom_pad, resample in (
        (12, 12, 6, 6, Image.Resampling.LANCZOS),
        (0, 0, 10, 10, Image.Resampling.LANCZOS),
        (15, 15, 12, 12, Image.Resampling.LANCZOS),
        (5, 2, 6, 5, Image.Resampling.BICUBIC),
    ):
        line = image.crop((max(0, left - left_pad), max(0, upper - top_pad),
                           min(image.width, right + right_pad), min(image.height, lower + bottom_pad)))
        line = ImageOps.autocontrast(line.convert("L"))
        enlarged = line.resize((line.width * 5, line.height * 5), resample)
        result, _ = engine(enlarged.convert("RGB"), use_det=False, use_cls=False)
        for value, score in result or ():
            value = value.strip().replace("：", ":")
            value = re.sub(r"\s+", "", value)
            match = POSTER_TIME_LINE.fullmatch(value)
            if (score >= 0.85 and match
                    and (int(match[1]) != int(match[3]) or int(match[2]) <= int(match[4]))):
                readings.add(value)
    return next(iter(readings)) if len(readings) == 1 else None


def _stamp(moment):
    return format_utc_iso(moment)


def ocr_pending_revisions(engine, *, limit=3, fetcher=None, recognizer=None, now=None, revision_id=None) -> dict:
    clock = now or (lambda: datetime.now(timezone.utc))
    with Session(engine) as db:
        query = select(AnnouncementRevision, Announcement.source_key).join(
                Announcement, Announcement.latest_revision_id == AnnouncementRevision.id,
        ).where(
                AnnouncementRevision.content_kind == "official_media",
                or_(AnnouncementRevision.ocr_status.is_(None), AnnouncementRevision.ocr_status.in_(("queued", "retry", "failed"))),
                AnnouncementRevision.ocr_attempts < MAX_OCR_ATTEMPTS,
                or_(AnnouncementRevision.ocr_retry_at.is_(None), AnnouncementRevision.ocr_retry_at <= _stamp(clock())),
        )
        if revision_id is not None:
            query = query.where(AnnouncementRevision.id == revision_id)
        revisions = db.execute(query.order_by(AnnouncementRevision.ocr_retry_at.asc().nullsfirst(),
                                             AnnouncementRevision.id).limit(limit)).all()
    if not revisions:
        return {"processed": 0, "done": 0, "empty": 0, "failed": 0}

    fetch = fetcher or _fetch_image
    recognize = recognizer or _default_recognizer()
    insert = sqlite_insert if engine.dialect.name == "sqlite" else pg_insert
    counts = {"processed": 0, "done": 0, "empty": 0, "failed": 0}

    for rev, source_key in revisions:
        counts["processed"] += 1
        urls = extract_image_urls(rev.body)
        images = dict(rev.ocr_images or {})
        attempted = set(images.pop(ATTEMPTED_IMAGES, []))
        untouched = [url for url in urls if url not in images and url not in attempted]
        for url in untouched[:MAX_IMAGES_PER_PASS]:
            attempted.add(url)
            try:
                images[url] = recognize(fetch(url)).strip()
            except SoftTimeLimitExceeded:
                raise
            except InvalidMedia:
                images[url] = None
            except httpx.HTTPStatusError as error:
                if error.response.status_code < 500 and error.response.status_code not in (408, 429):
                    images[url] = None
            except Exception:
                continue
        queued = len(untouched) > MAX_IMAGES_PER_PASS
        attempt = rev.ocr_attempts + int(not queued)
        pending = any(url not in images for url in urls)
        combined = "\n".join(images[url] for url in urls if images.get(url)).strip()
        if queued:
            status = "queued"
            images[ATTEMPTED_IMAGES] = [url for url in urls if url in attempted and url not in images]
        elif pending and attempt < MAX_OCR_ATTEMPTS:
            status = "retry"
        elif pending or any(images.get(url) is None for url in urls):
            status = "partial" if combined else "failed"
        else:
            status = "done" if combined else "empty"
        retry_at = _stamp(clock() + timedelta(minutes=5 * 2 ** (attempt - 1))) if status == "retry" else None
        if queued:
            retry_at = _stamp(clock())
        stored_attempt = MAX_OCR_ATTEMPTS if status == "failed" else attempt
        with Session(engine) as db, db.begin():
            result = db.execute(update(AnnouncementRevision).where(
                AnnouncementRevision.id == rev.id, AnnouncementRevision.ocr_attempts == rev.ocr_attempts,
                AnnouncementRevision.ocr_retry_at == rev.ocr_retry_at,
            ).values(ocr_text=(combined or None) if status not in ("queued", "retry") else None, ocr_status=status, ocr_attempts=stored_attempt,
                     ocr_retry_at=retry_at, ocr_images=images))
            if not result.rowcount:
                continue
            if (status in ("done", "partial") and combined and not source_key.endswith("-cn-bili")
                    and source_key != "starrail-cn-special"):
                candidate = {
                    "kind": "activity",
                    "title": rev.title,
                    "title_quote": rev.title,
                    "start": None,
                    "end": None,
                    "automation_note": "已通过本地 OCR 识别图片文字，日程仍需通过自动证据校验。",
                }
                keys = {
                    "announcement_revision_id": rev.id,
                    "extractor": EXTRACTOR,
                    "model": MODEL,
                }
                db.execute(insert(EventProposalBatch).values(
                    **keys,
                    candidates=[candidate],
                    created_at=utc_now_iso(),
                ).on_conflict_do_nothing(index_elements=list(keys)))
        bucket = status if status in ("done", "empty", "queued", "partial") else "failed"
        counts[bucket] = counts.get(bucket, 0) + 1
    gc.collect()
    return counts


def main():
    parser = argparse.ArgumentParser(description="对官网公告和官方动态图片执行本地 OCR 识别")
    parser.add_argument("--limit", type=int, default=3)
    parser.add_argument("--revision", type=int)
    args = parser.parse_args()
    engine = make_engine()
    try:
        result = ocr_pending_revisions(engine, limit=args.limit, revision_id=args.revision)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
