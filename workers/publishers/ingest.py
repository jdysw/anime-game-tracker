import asyncio
from datetime import datetime, timezone
from hashlib import sha256

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from apps.api.models import Announcement, AnnouncementRevision, Event, Source
from workers.collectors.community_forecasts import read_community_forecasts
from workers.collectors.arknights import read_arknights_news
from workers.collectors.bilibili_dynamics import BILIBILI_DYNAMIC_SOURCES, read_bilibili_dynamics
from workers.collectors.bilibili_livestreams import read_bilibili_livestreams
from workers.collectors.endfield import read_endfield_news
from workers.collectors.ffxiv import read_ffxiv_news
from workers.collectors.gacha_core import read_gacha_core
from workers.collectors.genshin import read_genshin_news
from workers.collectors.launch_calendar import discover_launches
from workers.collectors.mihoyo import MIHOYO_SOURCES, read_mihoyo_news
from workers.collectors.starrail_special import read_starrail_special
from workers.collectors.nte import read_nte_news
from workers.collectors.promilia import read_promilia_news
from workers.collectors.re1999 import read_re1999_news
from workers.collectors.re1999_weibo import read_re1999_weibo
from workers.collectors.rss import read_feed
from workers.collectors.silverpalace import read_silverpalace_launch
from workers.collectors.sra import SRA_SOURCES, read_sra_activities
from workers.collectors.taptap_launches import read_taptap_launches
from workers.collectors.wuwa import read_wuwa_news
from workers.processors.extract import extract_candidates
from workers.publishers.event_history import record


def ingest(engine, location, *, source_key, source_name, game, source_url,
           publish_structured=False, collector="rss"):
    if collector == "launch_discovery":
        return discover_launches()
    observed_at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    skipped_articles = []
    readers = {
        "arknights": read_arknights_news,
        "endfield": read_endfield_news,
        "genshin": read_genshin_news,
        "wuwa": read_wuwa_news,
        "re1999": read_re1999_news,
        "re1999_weibo": read_re1999_weibo,
        "silverpalace_launch": read_silverpalace_launch,
        "taptap_launches": read_taptap_launches,
        "bilibili_livestreams": read_bilibili_livestreams,
        "gacha_core": read_gacha_core,
        "promilia": read_promilia_news,
        "nte": read_nte_news,
        "ffxiv": read_ffxiv_news,
    }
    sra_by_collector = {src["collector"]: gid for gid, src in SRA_SOURCES.items()}
    bili_dyn_by_collector = {src["collector"]: gkey for gkey, src in BILIBILI_DYNAMIC_SOURCES.items()}
    if (collector in readers or collector in MIHOYO_SOURCES or collector in sra_by_collector
            or collector in bili_dyn_by_collector or collector in {"community_forecasts", "starrail_special"}):
        if publish_structured:
            raise ValueError("真实公告应先归档")
        if collector == "re1999_weibo":
            items = asyncio.run(read_re1999_weibo(article_url=location, skipped_articles=skipped_articles))
        elif collector == "arknights" and location:
            items = asyncio.run(read_arknights_news(article_url=location))
        elif collector == "silverpalace_launch":
            items = asyncio.run(read_silverpalace_launch(skipped_articles=skipped_articles))
        elif collector in readers:
            items = asyncio.run(readers[collector]())
        elif collector == "community_forecasts":
            items = asyncio.run(read_community_forecasts(source_key))
        elif collector == "starrail_special":
            items = asyncio.run(read_starrail_special(engine))
        elif collector in sra_by_collector:
            items = asyncio.run(read_sra_activities(sra_by_collector[collector]))
        elif collector in bili_dyn_by_collector:
            items = asyncio.run(read_bilibili_dynamics(bili_dyn_by_collector[collector]))
        else:
            items = asyncio.run(read_mihoyo_news(collector))
    elif collector == "rss":
        items = read_feed(location)
    else:
        raise ValueError(f"未知采集器: {collector}")
    counts = {"announcements": 0, "events": 0, "rejected": 0}
    if skipped_articles:
        counts["skipped_articles"] = skipped_articles
    insert = sqlite_insert if engine.dialect.name == "sqlite" else pg_insert
    with Session(engine) as db, db.begin():
        db.execute(insert(Source).values(
            key=source_key, name=source_name, game=game, url=source_url, region="CN",
        ).on_conflict_do_nothing(index_elements=[Source.key]))
        source = db.scalar(select(Source).where(Source.key == source_key).with_for_update())
        if (source.name, source.game, source.url) != (source_name, game, source_url):
            raise ValueError("来源标识已绑定到其他配置")

        for item in items:
            announcement = db.scalar(select(Announcement).filter_by(
                source_key=source_key, external_id=item.external_id,
            ))
            if announcement is None:
                announcement = Announcement(
                    source_key=source_key, external_id=item.external_id, observed_at=observed_at,
                )
                db.add(announcement)
                db.flush()
            elif announcement.observed_at >= observed_at:
                continue
            announcement.observed_at = observed_at
            revision = db.scalar(select(AnnouncementRevision).filter_by(
                announcement_id=announcement.id,
            ).order_by(AnnouncementRevision.id.desc()).limit(1))
            # Keep digests compatible with RSS archives created before content_kind was added.
            digest = sha256(item.model_dump_json(exclude_defaults=True).encode()).hexdigest()
            if revision is None or revision.digest != digest:
                revision = AnnouncementRevision(
                    announcement_id=announcement.id, digest=digest, title=item.title,
                    url=item.url, body=item.body, content_kind=item.content_kind,
                    observed_at=observed_at,
                )
                db.add(revision)
                db.flush()
                counts["announcements"] += 1
            if publish_structured:
                try:
                    candidates = extract_candidates(item.body)
                except ValueError:
                    counts["rejected"] += 1
                    continue
                counts["events"] += reconcile(db, announcement.id, revision.id, candidates)
    return counts


def reconcile(db, announcement_id, evidence_id, candidates):
    current = {
        event.event_key: event
        for event in db.scalars(select(Event).filter_by(announcement_id=announcement_id))
    }
    changed = 0
    for candidate in candidates:
        values = candidate.model_dump(exclude={"key"})
        event = current.pop(candidate.key, None)
        if event is None:
            event = Event(announcement_id=announcement_id, event_key=candidate.key)
            db.add(event)
        if not event.active or any(getattr(event, key) != value for key, value in values.items()):
            for key, value in values.items():
                setattr(event, key, value)
            record(db, event, evidence_id, active=True)
            changed += 1
        else:
            event.evidence_id = evidence_id
    for event in current.values():
        if event.active:
            record(db, event, evidence_id, active=False)
            changed += 1
    return changed
