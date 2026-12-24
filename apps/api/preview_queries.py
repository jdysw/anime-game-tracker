from datetime import date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import defer

from apps.api.banner_previews import (
    OFFICIAL_SOURCES,
    SchedulePreview,
    derive_manual_preview_aliases,
    normalize_preview_version,
    schedule_previews,
    with_community_updates,
)
from apps.api.community_forecasts import FEEDS, SNAPSHOT_ID, date_window
from apps.api.models import (
    Announcement,
    AnnouncementRevision,
    Event,
    ForecastDecision,
    ManualPreview,
    Source,
)
from apps.api.version_cycles import estimate_cycle_versions, estimate_preview_version_end


def active_schedules():
    return (
        select(Event, Source, AnnouncementRevision, Announcement)
        .select_from(Event)
        .join(AnnouncementRevision, Event.evidence_id == AnnouncementRevision.id)
        .join(Announcement, AnnouncementRevision.announcement_id == Announcement.id)
        .join(Source)
        .where(Event.active.is_(True), Source.region == "CN")
        .options(defer(AnnouncementRevision.ocr_text), defer(AnnouncementRevision.ocr_images))
    )


def read_schedule_previews(
    db,
    today: date,
    kind: Literal["banner", "version"] | None = None,
    *,
    include_cycle_estimates: bool = False,
):
    from workers.collectors.starrail_special import SOURCE as special_source, picture_opening, topic_payload
    from workers.ocr_recap_extract import extract_starrail_recap_previews
    from workers.processors.proposals import announcement_reference_day
    from apps.api.version_evidence import version_number

    snapshots = db.execute(
        select(AnnouncementRevision.body, Source, Announcement.observed_at)
        .select_from(AnnouncementRevision)
        .join(Announcement)
        .join(Source)
        .where(
            Source.key.in_(FEEDS),
            Source.region == "CN",
            Announcement.external_id == SNAPSHOT_ID,
            AnnouncementRevision.id == Announcement.latest_revision_id,
        )
    ).all()
    decisions = {item.candidate_key: item for item in db.scalars(select(ForecastDecision))}
    catalog = with_community_updates(snapshots, decisions)
    if kind != "version":
        topics = db.scalars(
            select(AnnouncementRevision)
            .join(Announcement)
            .where(
                Announcement.source_key == special_source["source_key"],
                AnnouncementRevision.id == Announcement.latest_revision_id,
            )
            .order_by(AnnouncementRevision.id.desc())
        )
        seen_specials = set()
        for revision in topics:
            data = topic_payload(revision.body)
            if not data or not data.get("pools") or data["version"] in seen_specials:
                continue
            seen_specials.add(data["version"])
            observed = date.fromisoformat(data["observed_day"])
            expires = observed + timedelta(days=65)
            if today > expires:
                continue
            for index, pool in enumerate(data["pools"]):
                announced = pool.get("starts_on") or picture_opening(
                    (revision.ocr_images or {}).get(pool.get("picture")),
                    observed,
                )
                pool_end = pool.get("ends_on")
                latest_day = max(expires.isoformat(), pool_end) if pool_end else expires.isoformat()
                catalog.append(
                    SchedulePreview(
                        id=f"starrail-special-{data['version']}-{index}",
                        game=special_source["game"],
                        version=data["version"],
                        title=pool["title"],
                        aliases=(pool["target"],),
                        earliest=observed.isoformat(),
                        latest=latest_day,
                        source=special_source["source_name"],
                        url=revision.url,
                        pool=pool["pool"],
                        phase=pool["phase"],
                        official=True,
                        anchor_undated=False,
                        announced_on=announced,
                        starts_at=pool.get("starts_at"),
                        ends_on=pool_end,
                        ends_at=pool.get("ends_at"),
                        estimate=None if announced else "具体跃迁时段待官方公告",
                    )
                )
        recaps = db.execute(
            select(AnnouncementRevision, Source, Announcement)
            .select_from(AnnouncementRevision)
            .join(Announcement)
            .join(Source)
            .where(
                Announcement.source_key == "starrail-cn-bili",
                AnnouncementRevision.id == Announcement.latest_revision_id,
                AnnouncementRevision.ocr_text.is_not(None),
                AnnouncementRevision.ocr_text.contains("跃迁情报"),
            )
            .order_by(AnnouncementRevision.id.desc())
            .limit(4)
        ).all()
        for revision, source, announcement in recaps:
            version = version_number(revision.title)
            if not version or version in seen_specials:
                continue
            pools = extract_starrail_recap_previews(revision.title, revision.ocr_text)
            if not pools:
                continue
            observed = announcement_reference_day(revision.body, revision.observed_at)
            expires = observed + timedelta(days=65)
            if today > expires:
                continue
            seen_specials.add(version)
            public_url = announcement.public_url(revision.url)
            for index, pool in enumerate(pools):
                catalog.append(
                    SchedulePreview(
                        id=f"starrail-recap-{version}-{index}",
                        game=special_source["game"],
                        version=version,
                        title=pool["title"],
                        aliases=(pool["target"],),
                        earliest=observed.isoformat(),
                        latest=expires.isoformat(),
                        source=source.name,
                        url=public_url,
                        pool=pool["pool"],
                        phase=pool["phase"],
                        official=True,
                        anchor_undated=True,
                    )
                )
    for item in db.scalars(select(ManualPreview).order_by(ManualPreview.id)):
        if item.game not in OFFICIAL_SOURCES or item.kind not in {"banner", "version"}:
            continue
        earliest_day, latest_day = date_window(item.day)
        aliases = tuple(derive_manual_preview_aliases(item.kind, item.title, item.aliases)) or (item.title,)
        catalog.append(
            SchedulePreview(
                id=f"manual-{item.id}",
                game=item.game,
                version=normalize_preview_version(item.version),
                kind=item.kind,
                phase=(item.phase or "") if item.kind == "banner" else "",
                pool=(item.pool if item.pool in {"role", "weapon"} else "role") if item.kind == "banner" else "",
                title=item.title,
                aliases=aliases,
                earliest=earliest_day,
                latest=latest_day,
                source=item.source,
                url=item.url,
                estimate=item.estimate,
                estimated_on=None if item.official else item.day,
                announced_on=item.day if item.official else None,
                official=bool(item.official),
            )
        )
    active = [
        preview
        for preview in catalog
        if today.isoformat() <= preview.latest and (kind is None or preview.kind == kind)
    ]
    previews: list[dict] = []
    if active:
        sources = set().union(*(OFFICIAL_SOURCES[preview.game] for preview in active))
        earliest = date.fromisoformat(min(preview.earliest for preview in catalog))
        latest = date.fromisoformat(max(preview.latest for preview in catalog))
        rows = db.execute(
            active_schedules().where(
                (Source.key.in_(sources)) | (Event.kind == "launch"),
                Event.kind.in_({"activity", "version", "launch"}),
                Event.starts_on >= earliest,
                Event.starts_on <= latest,
            )
        ).all()
        announcements = db.execute(
            select(AnnouncementRevision, Source, Announcement)
            .select_from(AnnouncementRevision)
            .join(Announcement)
            .join(Source)
            .where(
                Source.key.in_(sources),
                Source.region == "CN",
                AnnouncementRevision.content_kind.in_(("official_article", "official_media")),
                AnnouncementRevision.observed_at >= (earliest - timedelta(days=30)).isoformat(),
                AnnouncementRevision.id == Announcement.latest_revision_id,
            )
        ).all()
        previews = schedule_previews(rows, announcements, active, catalog)
    if include_cycle_estimates and kind in (None, "version"):
        recent_versions = db.execute(
            active_schedules().where(
                Event.kind == "version",
                Event.starts_on >= today - timedelta(days=90),
            )
        ).all()
        previews.extend(estimate_cycle_versions(recent_versions, previews, today))
    for preview in previews:
        if preview.get("kind") == "version" and not preview.get("version_ends_on"):
            raw_start = preview.get("announced_on") or preview.get("estimated_on") or preview.get("starts_on")
            start_iso = raw_start.isoformat() if isinstance(raw_start, date) else raw_start
            ver_end, is_est = estimate_preview_version_end(preview["game"], start_iso)
            preview["version_ends_on"] = ver_end
            preview["version_ends_estimated"] = is_est
    return previews


def read_upcoming_previews(db, as_of: date | None = None, kind: Literal["banner", "version"] | None = None):
    today = as_of or datetime.now(ZoneInfo("Asia/Shanghai")).date()
    return read_schedule_previews(db, today, kind, include_cycle_estimates=True)
