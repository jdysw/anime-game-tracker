import json
import os
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from urllib.parse import urlsplit

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from apps.api.models import Announcement, AnnouncementRevision, Source

CLAIM_TIME = timedelta(minutes=2)


class ArchiveIntegrityError(ValueError):
    pass


class ObjectArchive:
    def __init__(self, client, bucket):
        self.client = client
        self.bucket = bucket

    @classmethod
    def from_env(cls):
        keys = ("TRACKER_R2_BUCKET", "TRACKER_R2_ENDPOINT", "TRACKER_R2_ACCESS_KEY_ID", "TRACKER_R2_SECRET_ACCESS_KEY")
        bucket, endpoint, access_key, secret_key = values = [os.getenv(key) for key in keys]
        if not any(values):
            return None
        if not all(values):
            raise ValueError("请为归档进程提供完整的 R2 配置")
        url = urlsplit(endpoint)
        loopback = url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1")
        if (url.scheme != "https" and not loopback or not url.hostname
                or url.username or url.password or url.query or url.fragment):
            raise ValueError("R2 端点须使用 HTTPS，本机测试可使用回环 HTTP")
        client = boto3.client(
            "s3", endpoint_url=endpoint, region_name="auto",
            aws_access_key_id=access_key, aws_secret_access_key=secret_key,
            config=Config(
                signature_version="s3v4", s3={"addressing_style": "path"},
                request_checksum_calculation="when_required", response_checksum_validation="when_required",
                connect_timeout=5, read_timeout=10, retries={"total_max_attempts": 2, "mode": "standard"},
            ),
        )
        return cls(client, bucket)

    def save(self, key, payload):
        try:
            self.client.put_object(
                Bucket=self.bucket, Key=key, Body=payload, ContentType="application/json",
                IfNoneMatch="*",
            )
        except ClientError as error:
            if error.response.get("ResponseMetadata", {}).get("HTTPStatusCode") != 412:
                raise
        self.verify(key, payload)

    def verify(self, key, payload):
        stream = self.client.get_object(Bucket=self.bucket, Key=key)["Body"]
        try:
            received = stream.read(len(payload) + 1)
        finally:
            stream.close()
        if received != payload:
            raise ArchiveIntegrityError("R2 对象与数据库快照不一致")


def snapshot_payload(db, revision_id):
    revision, announcement, source = db.execute(select(
        AnnouncementRevision, Announcement, Source,
    ).select_from(AnnouncementRevision).join(
        Announcement, AnnouncementRevision.announcement_id == Announcement.id,
    ).join(Source, Announcement.source_key == Source.key).where(
        AnnouncementRevision.id == revision_id,
    )).one()
    data = {
        "schema_version": 1,
        "source": {"key": source.key, "name": source.name, "game": source.game,
                   "region": source.region, "url": source.url},
        "announcement_external_id": announcement.external_id,
        "revision": {"id": revision.id, "title": revision.title, "url": revision.url,
                     "body": revision.body, "content_kind": revision.content_kind,
                     "observed_at": revision.observed_at},
    }
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def snapshot_key(payload):
    digest = sha256(payload).hexdigest()
    return f"snapshots/v1/{digest[:2]}/{digest}.json"


def stamp(moment):
    return moment.isoformat(timespec="microseconds")


def claim_snapshot(engine, now):
    revision = AnnouncementRevision
    ready = (
        revision.archive_key.is_(None),
        or_(revision.archive_available_at.is_(None), revision.archive_available_at <= stamp(now)),
    )
    next_id = select(revision.id).where(*ready).order_by(revision.id).limit(1)
    if engine.dialect.name == "postgresql":
        next_id = next_id.with_for_update(skip_locked=True)
    with engine.begin() as connection:
        return connection.execute(update(revision).where(
            revision.id == next_id.scalar_subquery(), *ready,
        ).values(
            archive_attempts=revision.archive_attempts + 1, archive_available_at=stamp(now + CLAIM_TIME),
        ).returning(revision.id, revision.archive_attempts)).one_or_none()


def archive_pending(engine, storage, *, limit=20):
    copied = failed = 0
    for _ in range(limit):
        claimed = claim_snapshot(engine, datetime.now(timezone.utc))
        if claimed is None:
            break
        revision_id, attempt = claimed
        try:
            with Session(engine) as db:
                payload = snapshot_payload(db, revision_id)
            key = snapshot_key(payload)
            storage.save(key, payload)
            values = {"archive_key": key, "archive_available_at": None, "archive_error": None}
        except (BotoCoreError, ClientError, ArchiveIntegrityError) as error:
            delay = min(3600, 60 * 2 ** min(attempt - 1, 6))
            values = {
                "archive_available_at": stamp(datetime.now(timezone.utc) + timedelta(seconds=delay)),
                "archive_error": "integrity" if isinstance(error, ArchiveIntegrityError) else "storage",
            }
        with engine.begin() as connection:
            result = connection.execute(update(AnnouncementRevision).where(
                AnnouncementRevision.id == revision_id,
                AnnouncementRevision.archive_attempts == attempt,
                AnnouncementRevision.archive_key.is_(None),
            ).values(**values))
            if result.rowcount:
                if "archive_key" in values:
                    copied += 1
                else:
                    failed += 1
    return {"copied": copied, "failed": failed}


def archive_status(db):
    revision = AnnouncementRevision
    total, copied, errors = db.execute(select(
        func.count(revision.id), func.count(revision.archive_key), func.count(revision.archive_error),
    )).one()
    return {"total": total, "copied": copied, "pending": total - copied, "errors": errors}
