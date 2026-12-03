import argparse
import gc
import io
import json
import re
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from apps.api.db import make_engine
from apps.api.models import AnnouncementRevision, EventProposalBatch

EXTRACTOR = "media-ocr-v1"
MODEL = "rapidocr-onnxruntime"
MAX_IMAGE_BYTES = 15 * 1024 * 1024
MAX_IMAGES_PER_REVISION = 6
MAX_IMAGE_WIDTH = 1600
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


def is_allowed_media_url(url: str) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not host:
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
        if len(urls) >= MAX_IMAGES_PER_REVISION:
            break
    return urls


def _fetch_image(url: str) -> bytes:
    with httpx.Client(timeout=20.0, follow_redirects=True) as client:
        response = client.get(url)
        response.raise_for_status()
        if len(response.content) > MAX_IMAGE_BYTES:
            raise ValueError("图片体积超过 15MB 限制")
        return response.content


def _default_recognizer():
    from PIL import Image
    from rapidocr_onnxruntime import RapidOCR

    engine = RapidOCR()

    def recognize(raw: bytes) -> str:
        with Image.open(io.BytesIO(raw)) as loaded:
            image = loaded.convert("RGB")
        if image.width > MAX_IMAGE_WIDTH:
            image.thumbnail((MAX_IMAGE_WIDTH, MAX_IMAGE_WIDTH * 10))
        result, _ = engine(image)
        lines = [
            text.strip()
            for _, text, score in (result or [])
            if score >= 0.55 and text and text.strip()
        ]
        return "\n".join(lines)

    return recognize


def ocr_pending_revisions(engine, *, limit=3, fetcher=None, recognizer=None) -> dict:
    latest = select(func.max(AnnouncementRevision.id)).group_by(AnnouncementRevision.announcement_id)
    with Session(engine) as db:
        revisions = list(db.scalars(
            select(AnnouncementRevision).where(
                AnnouncementRevision.id.in_(latest),
                AnnouncementRevision.content_kind == "official_media",
                AnnouncementRevision.ocr_status.is_(None),
            ).order_by(AnnouncementRevision.id).limit(limit)
        ))
    if not revisions:
        return {"processed": 0, "done": 0, "empty": 0, "failed": 0}

    fetch = fetcher or _fetch_image
    recognize = recognizer or _default_recognizer()
    insert = sqlite_insert if engine.dialect.name == "sqlite" else pg_insert
    counts = {"processed": 0, "done": 0, "empty": 0, "failed": 0}

    for rev in revisions:
        counts["processed"] += 1
        urls = extract_image_urls(rev.body)
        if not urls:
            with Session(engine) as db, db.begin():
                row = db.get(AnnouncementRevision, rev.id)
                row.ocr_status = "empty"
            counts["empty"] += 1
            continue
        texts = []
        had_error = False
        for url in urls:
            try:
                raw = fetch(url)
                text = recognize(raw).strip()
                if text:
                    texts.append(text)
            except Exception:
                had_error = True
        combined = "\n".join(texts).strip()
        status = "done" if combined else ("failed" if had_error else "empty")
        with Session(engine) as db, db.begin():
            row = db.get(AnnouncementRevision, rev.id)
            row.ocr_text = combined or None
            row.ocr_status = status
            if status == "done":
                candidate = {
                    "kind": "activity",
                    "title": row.title,
                    "title_quote": row.title,
                    "start": None,
                    "end": None,
                    "automation_note": "已通过本地 OCR 识别图片文字，日程仍需通过自动证据校验。",
                }
                keys = {
                    "announcement_revision_id": row.id,
                    "extractor": EXTRACTOR,
                    "model": MODEL,
                }
                db.execute(insert(EventProposalBatch).values(
                    **keys,
                    candidates=[candidate],
                    created_at=datetime.now(timezone.utc).isoformat(timespec="microseconds"),
                ).on_conflict_do_nothing(index_elements=list(keys)))
        counts[status] += 1
    gc.collect()
    return counts


def main():
    parser = argparse.ArgumentParser(description="对纯图片官网公告执行本地 OCR 识别")
    parser.add_argument("--limit", type=int, default=3)
    args = parser.parse_args()
    engine = make_engine()
    try:
        result = ocr_pending_revisions(engine, limit=args.limit)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
