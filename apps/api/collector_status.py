from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apps.api.community_forecasts import FEEDS, SNAPSHOT_ID, make_candidate_key, read_forecast_snapshot_full
from apps.api.models import Announcement, AnnouncementRevision, ForecastDecision, Source


def collector_status(engine):
    from apps.api.models import CollectionRun
    from workers.collector_registry import SOURCE_INDEX
    from workers.collection_config import paused_collection_sources
    from workers.collectors.gacha_core import load_gacha_core_health

    with Session(engine) as db:
        sources = list(db.scalars(select(Source).where(Source.region == "CN").order_by(Source.key)))
        source_games = {src["source_key"]: src.get("game") or src["source_name"]
                        for src in SOURCE_INDEX.values()}
        source_games.update({source.key: source.game for source in sources})
        source_games.update({key: feed.game for key, feed in FEEDS.items()})
        latest_revisions = select(func.max(AnnouncementRevision.id)).group_by(AnnouncementRevision.announcement_id)
        decisions = {item.candidate_key: item for item in db.scalars(select(ForecastDecision))}
        pending_by_source: dict[str, int] = {}
        for body, source_key in db.execute(
            select(AnnouncementRevision.body, Announcement.source_key).select_from(AnnouncementRevision)
            .join(Announcement).where(
                Announcement.source_key.in_(FEEDS), Announcement.external_id == SNAPSHOT_ID,
                AnnouncementRevision.id.in_(latest_revisions),
            )
        ):
            try:
                _, pending_rows = read_forecast_snapshot_full(body)
            except (TypeError, ValueError, KeyError):
                continue
            unresolved = 0
            for item in pending_rows:
                cand_key = item.get("candidate_key") or make_candidate_key(
                    source_key, item["version"], item.get("phase", ""), item.get("raw_slug") or item["id"],
                )
                if cand_key not in decisions:
                    unresolved += 1
            pending_by_source[source_key] = unresolved

        runs_summary = []
        paused = paused_collection_sources()
        latest = select(func.max(CollectionRun.id)).group_by(CollectionRun.source_key)
        runs = {run.source_key: run for run in db.scalars(
            select(CollectionRun).where(CollectionRun.id.in_(latest))
        )}
        # Keep the latest successful observation per component across partial runs.
        component_keys = [key for key, source in SOURCE_INDEX.items()
                          if source["collector"] in {"bilibili_livestreams", "gacha_core", "wuwa", "re1999"}]
        components = {}
        for key in component_keys:
            recent = db.execute(select(CollectionRun.finished_at, CollectionRun.counts)
                                .where(CollectionRun.source_key == key,
                                       CollectionRun.status.in_(("succeeded", "partial", "stale")))
                                .order_by(CollectionRun.id.desc()).limit(96))
            states = {}
            for finished, counts in recent:
                for name, state in ((counts or {}).get("components") or {}).items():
                    detail = states.setdefault(name, {"status": state, "observed_at": finished})
                    if state == "ok":
                        detail.setdefault("last_success_at", finished)
            if states:
                components[key] = states
        for source_key, game in sorted(source_games.items()):
            last = runs.get(source_key)
            entry = {
                "source_key": source_key,
                "game": game,
                "status": "paused" if source_key in paused else last.status if last else "never",
                "finished_at": last.finished_at if last else None,
                "error_code": last.error_code if last else None,
            }
            if source_key in components:
                entry["components"] = components[source_key]
            if source_key in FEEDS:
                entry["pending_count"] = pending_by_source.get(source_key, 0)
            runs_summary.append(entry)
    return {
        "sources": runs_summary,
        "gacha_core": load_gacha_core_health(),
    }
