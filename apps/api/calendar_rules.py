import re
from datetime import timedelta

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import aliased

from apps.api.models import Announcement, AnnouncementRevision, Event, Source


def endfield_open_activities(start):
    next_event, next_announcement = aliased(Event), aliased(Announcement)
    maintenance_already_started = select(next_event.id).join(
        next_announcement, next_event.announcement_id == next_announcement.id,
    ).where(next_announcement.source_key == "endfield-cn", next_event.kind == "version",
            next_event.active.is_(True), next_event.starts_on > Event.starts_on,
            next_event.starts_on < start).exists()
    open_reconstruction = and_(
        Source.game == "明日方舟：终末地", Event.kind == "activity", Event.ends_on.is_(None),
        or_(Event.title.contains("重构寻访"), Event.title.contains("重构申领")),
        Event.evidence_excerpt.contains("版本更新维护前"), ~maintenance_already_started,
    )
    open_arsenal = and_(
        Source.game == "明日方舟：终末地", Event.kind == "activity", Event.ends_on.is_(None),
        Event.title.contains("武库申领"),
        Event.evidence_excerpt.contains("特许寻访"),
        Event.starts_on >= start - timedelta(days=90),
    )
    return or_(open_reconstruction, open_arsenal)


def activity_end_hint(item):
    excerpt = item.evidence_excerpt or ""
    end_hint = None
    if item.kind == "activity" and item.ends_on is None:
        if ("重构寻访" in item.title or "重构申领" in item.title) and "版本更新维护前" in excerpt:
            end_hint = "版本更新维护前"
        elif "武库申领" in item.title:
            if match := re.search(r"于(\d+)(?:次|期)「?特许寻访」?(?:活动)?后结束", excerpt):
                end_hint = f"{match.group(1)}次特许寻访后结束"
    return end_hint


def ffxiv_name_lookup(db):
    ffxiv_minor_cache: dict[str, str | None] = {}

    def _ffxiv_minor_name(base_minor: str) -> str | None:
        if base_minor in ffxiv_minor_cache:
            return ffxiv_minor_cache[base_minor]
        token = f"{base_minor}版本「"
        titles = db.scalars(
            select(AnnouncementRevision.title)
            .join(Announcement)
            .where(Announcement.source_key == "ffxiv-cn", AnnouncementRevision.title.contains(token))
            .order_by(AnnouncementRevision.id.desc())
            .limit(3)
        ).all()
        found = None
        for raw_title in titles:
            m = re.search(rf"{re.escape(base_minor)}\s*版本「([^」]+)」", raw_title)
            if m:
                found = m.group(1).strip()
                break
        ffxiv_minor_cache[base_minor] = found
        return found

    return _ffxiv_minor_name
