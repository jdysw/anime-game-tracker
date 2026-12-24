from datetime import date

from sqlalchemy import JSON, Date, ForeignKey, Index, String, Text, UniqueConstraint, event, or_, text, update
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.db import Base


class Source(Base):
    __tablename__ = "sources"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    game: Mapped[str] = mapped_column(String(200))
    url: Mapped[str] = mapped_column(Text)
    region: Mapped[str] = mapped_column(String(16))


class Announcement(Base):
    __tablename__ = "announcements"
    __table_args__ = (UniqueConstraint("source_key", "external_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source_key: Mapped[str] = mapped_column(ForeignKey("sources.key"))
    external_id: Mapped[str] = mapped_column(String(64))
    observed_at: Mapped[str] = mapped_column(String(32))
    official_url: Mapped[str | None] = mapped_column(Text)
    latest_revision_id: Mapped[int | None] = mapped_column(index=True)

    def public_url(self, fallback: str) -> str:
        if self.official_url:
            return self.official_url
        if self.source_key == "genshin-cn":
            return fallback.split("#ann-", 1)[0]
        return fallback


class AnnouncementRevision(Base):
    __tablename__ = "announcement_revisions"

    id: Mapped[int] = mapped_column(primary_key=True)
    announcement_id: Mapped[int] = mapped_column(ForeignKey("announcements.id"), index=True)
    digest: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(Text)
    url: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    content_kind: Mapped[str] = mapped_column(String(24), server_default="rss_summary")
    observed_at: Mapped[str] = mapped_column(String(32))
    archive_key: Mapped[str | None] = mapped_column(String(120))
    archive_attempts: Mapped[int] = mapped_column(server_default="0")
    archive_available_at: Mapped[str | None] = mapped_column(String(32))
    archive_error: Mapped[str | None] = mapped_column(String(24))
    ocr_text: Mapped[str | None] = mapped_column(Text)
    ocr_status: Mapped[str | None] = mapped_column(String(24))
    ocr_attempts: Mapped[int] = mapped_column(server_default="0")
    ocr_retry_at: Mapped[str | None] = mapped_column(String(32))
    ocr_images: Mapped[dict | None] = mapped_column(JSON)

    __table_args__ = (
        Index(
            "ix_announcement_revisions_archive_pending", "archive_available_at", "id",
            sqlite_where=text("archive_key IS NULL"), postgresql_where=text("archive_key IS NULL"),
        ),
        Index("ix_announcement_revisions_announcement_id_id", "announcement_id", "id"),
    )


@event.listens_for(AnnouncementRevision, "after_insert")
def _sync_announcement_latest_revision(_mapper, connection, target):
    connection.execute(
        update(Announcement)
        .where(
            Announcement.id == target.announcement_id,
            or_(
                Announcement.latest_revision_id.is_(None),
                Announcement.latest_revision_id < target.id,
            ),
        )
        .values(latest_revision_id=target.id)
    )


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (
        UniqueConstraint("announcement_id", "event_key"),
        Index("ix_events_active_kind_starts_on", "active", "kind", "starts_on"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    announcement_id: Mapped[int] = mapped_column(ForeignKey("announcements.id"))
    event_key: Mapped[str] = mapped_column(String(100))
    active: Mapped[bool]
    title: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(32))
    starts_on: Mapped[date] = mapped_column(Date, index=True)
    ends_on: Mapped[date | None] = mapped_column(Date, index=True)
    evidence_id: Mapped[int] = mapped_column(ForeignKey("announcement_revisions.id"), index=True)
    starts_at: Mapped[str | None] = mapped_column(String(5))
    ends_at: Mapped[str | None] = mapped_column(String(5))
    evidence_excerpt: Mapped[str | None] = mapped_column(Text)


class EventRevision(Base):
    __tablename__ = "event_revisions"

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id"), index=True)
    evidence_id: Mapped[int] = mapped_column(ForeignKey("announcement_revisions.id"))
    active: Mapped[bool]
    title: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(32))
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date | None] = mapped_column(Date)
    starts_at: Mapped[str | None] = mapped_column(String(5))
    ends_at: Mapped[str | None] = mapped_column(String(5))
    evidence_excerpt: Mapped[str | None] = mapped_column(Text)


class EventProposalBatch(Base):
    __tablename__ = "event_proposal_batches"
    __table_args__ = (UniqueConstraint("announcement_revision_id", "extractor", "model"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    announcement_revision_id: Mapped[int] = mapped_column(
        ForeignKey("announcement_revisions.id"), index=True,
    )
    extractor: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(150))
    created_at: Mapped[str] = mapped_column(String(32))
    candidates: Mapped[list[dict]] = mapped_column(JSON)


class EventProposalReview(Base):
    __tablename__ = "event_proposal_reviews"
    __table_args__ = (
        UniqueConstraint("batch_id", "candidate_index"),
        UniqueConstraint("event_id", "announcement_revision_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("event_proposal_batches.id"))
    candidate_index: Mapped[int]
    announcement_revision_id: Mapped[int] = mapped_column(ForeignKey("announcement_revisions.id"))
    event_id: Mapped[int | None] = mapped_column(ForeignKey("events.id"))
    status: Mapped[str] = mapped_column(String(16))
    reviewer: Mapped[str] = mapped_column(String(100))
    reviewed_at: Mapped[str] = mapped_column(String(32))
    request: Mapped[dict] = mapped_column(JSON)
    linked_event_revision_id: Mapped[int | None] = mapped_column(
        ForeignKey("event_revisions.id", name="fk_event_proposal_reviews_linked_revision"), index=True,
    )
    linked_evidence_excerpt: Mapped[str | None] = mapped_column(Text)


class CollectionRun(Base):
    __tablename__ = "collection_runs"
    __table_args__ = (
        UniqueConstraint("task_id", "attempt"),
        Index("ix_collection_runs_source_id", "source_key", "id"),
        Index(
            "uq_collection_runs_active_source", "source_key", unique=True,
            sqlite_where=text("status = 'running'"), postgresql_where=text("status = 'running'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[str] = mapped_column(String(64))
    attempt: Mapped[int]
    source_key: Mapped[str] = mapped_column(String(100))
    trigger: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16))
    started_at: Mapped[str] = mapped_column(String(32))
    finished_at: Mapped[str | None] = mapped_column(String(32))
    error_code: Mapped[str | None] = mapped_column(String(32))
    counts: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class ForecastDecision(Base):
    __tablename__ = "forecast_decisions"

    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_key: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    source_key: Mapped[str] = mapped_column(String(100))
    game: Mapped[str] = mapped_column(String(200))
    version: Mapped[str] = mapped_column(String(32))
    phase: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(32))
    raw_slug: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(16))
    title: Mapped[str | None] = mapped_column(Text)
    aliases: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    reviewer: Mapped[str] = mapped_column(String(100))
    reviewed_at: Mapped[str] = mapped_column(String(32))


class ForecastArchive(Base):
    __tablename__ = "forecast_archives"

    candidate_key: Mapped[str] = mapped_column(String(160), primary_key=True)
    payload: Mapped[dict] = mapped_column(JSON)


class ManualPreview(Base):
    __tablename__ = "manual_previews"

    id: Mapped[int] = mapped_column(primary_key=True)
    game: Mapped[str] = mapped_column(String(200))
    version: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(32))
    phase: Mapped[str] = mapped_column(String(32), default="")
    pool: Mapped[str] = mapped_column(String(32), default="")
    title: Mapped[str] = mapped_column(Text)
    aliases: Mapped[list[str]] = mapped_column(JSON)
    day: Mapped[str] = mapped_column(String(10))
    official: Mapped[bool] = mapped_column(default=True)
    estimate: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(200))
    url: Mapped[str] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[str] = mapped_column(String(32))


class KvSnapshot(Base):
    __tablename__ = "kv_snapshots"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    payload: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[str] = mapped_column(String(32))
