import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from celery import Celery
from celery.exceptions import Retry
from celery.schedules import schedstate, schedule as IntervalSchedule
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.community_forecasts import FEEDS
from apps.api.db import make_engine
from apps.api.models import CollectionRun
from workers.cn_games_review import run_cn_game_review
from workers.collection_config import paused_collection_sources
from workers.collection_runs import CollectionFailed, collect, finish_run, start_run, timestamp
from workers.arknights_auto import run_auto_review, run_story_version_review
from workers.bilibili_dynamics_review import run_bilibili_dynamics_review
from workers.collectors.arknights import ARKNIGHTS_SOURCE
from workers.collectors.bilibili_dynamics import BILIBILI_DYNAMIC_SOURCES
from workers.collectors.bilibili_livestreams import BILIBILI_LIVESTREAM_SOURCE
from workers.collectors.endfield import ENDFIELD_SOURCE
from workers.collectors.ffxiv import FFXIV_SOURCE
from workers.collectors.gacha_core import GACHA_CORE_SOURCE, run_gacha_core_self_check
from workers.collectors.genshin import GENSHIN_SOURCE
from workers.collectors.launch_calendar import DISCOVERY_SOURCE
from workers.collectors.mihoyo import MIHOYO_SOURCES
from workers.collectors.starrail_special import SOURCE as STARRAIL_SPECIAL_SOURCE
from workers.collectors.nte import NTE_SOURCE
from workers.collectors.promilia import PROMILIA_SOURCE
from workers.collectors.re1999 import RE1999_SOURCE
from workers.collectors.re1999_weibo import RE1999_WEIBO_SOURCE
from workers.collectors.silverpalace import SILVERPALACE_SOURCE
from workers.collectors.sra import SRA_SOURCES
from workers.collectors.taptap_launches import TAPTAP_LAUNCH_SOURCE
from workers.collectors.wuwa import WUWA_SOURCE
from workers.endfield_review import run_endfield_review
from workers.extract_cli import extract_uncovered_revisions
from workers.ffxiv_review import run_ffxiv_review
from workers.gacha_core_review import run_gacha_core_review
from workers.silverpalace_banner_review import review_silverpalace_banners
from workers.genshin_review import run_genshin_review
from workers.genshin_links import sync_genshin_links as resolve_genshin_links
from workers.launch_review import review_launch_source
from workers.livestream_review import run_bilibili_livestream_review
from workers.mihoyo_review import run_mihoyo_review
from workers.ocr import ocr_pending_revisions
from workers.promilia_review import run_promilia_review
from workers.review_completion import complete_unreviewed
from workers.snapshot_archive import ObjectArchive, archive_pending
from workers.sra_review import run_sra_review
from workers.taptap_review import run_taptap_launch_review

MAX_RETRIES = 3
BILIBILI_DYNAMIC_KEYS = tuple(source["source_key"] for source in BILIBILI_DYNAMIC_SOURCES.values())
BILIBILI_COOLDOWN = timedelta(minutes=30)


class StaggeredCollectionSchedule(IntervalSchedule):
    def __init__(self, run_every, offset=0):
        super().__init__(run_every)
        self.offset = offset

    def is_due(self, last_run_at):
        now = self.now().timestamp()
        interval = self.seconds
        current_slot = now - (now - self.offset) % interval
        due = now - current_slot < min(60, interval / len(BILIBILI_DYNAMIC_KEYS))
        return schedstate(due and last_run_at.timestamp() < current_slot, current_slot + interval - now)

    def __reduce__(self):
        return type(self), (self.run_every, self.offset)


def scheduled_collections(
    interval, endfield_interval=0, starrail_interval=0, zzz_interval=0,
    genshin_interval=0, wuwa_interval=0, re1999_interval=0, nte_interval=0, *,
    re1999_weibo_interval=0, launch_discovery_interval=0, silverpalace_interval=0,
    taptap_launches_interval=0, bilibili_livestreams_interval=0,
    sra_interval=0, bilibili_dynamics_interval=0, promilia_interval=0, gacha_core_interval=0, ffxiv_interval=0,
    community_forecast_interval=0, starrail_special_interval=0,
):
    schedule = {}
    entries = [
        (ARKNIGHTS_SOURCE, interval),
        (ENDFIELD_SOURCE, endfield_interval),
        (MIHOYO_SOURCES["starrail"], starrail_interval),
        (STARRAIL_SPECIAL_SOURCE, starrail_special_interval),
        (MIHOYO_SOURCES["zzz"], zzz_interval),
        (GENSHIN_SOURCE, genshin_interval),
        (WUWA_SOURCE, wuwa_interval),
        (RE1999_SOURCE, re1999_interval),
        (RE1999_WEIBO_SOURCE, re1999_weibo_interval),
        (DISCOVERY_SOURCE, launch_discovery_interval),
        (SILVERPALACE_SOURCE, silverpalace_interval),
        (TAPTAP_LAUNCH_SOURCE, taptap_launches_interval),
        (BILIBILI_LIVESTREAM_SOURCE, bilibili_livestreams_interval),
        (NTE_SOURCE, nte_interval),
        (PROMILIA_SOURCE, promilia_interval),
        (GACHA_CORE_SOURCE, gacha_core_interval),
        (FFXIV_SOURCE, ffxiv_interval),
    ]
    for source in SRA_SOURCES.values():
        entries.append((source, sra_interval))
    for source in BILIBILI_DYNAMIC_SOURCES.values():
        entries.append((source, bilibili_dynamics_interval))
    entries.extend((feed.source, community_forecast_interval) for feed in FEEDS.values())
    for source, seconds in entries:
        if seconds == 0:
            continue
        if seconds < 60:
            raise ValueError("官网采集间隔须为 0 或至少 60 秒")
        schedule[source["source_key"] + "-archive"] = {
            "task": "workers.tasks.ingest_feed",
            "schedule": seconds,
            "args": (None,),
            "kwargs": {"trigger": "scheduled", **source},
            "options": {"expires": seconds},
        }
    if bilibili_dynamics_interval:
        for index, key in enumerate(BILIBILI_DYNAMIC_KEYS):
            offset = index * bilibili_dynamics_interval // len(BILIBILI_DYNAMIC_KEYS)
            schedule[key + "-archive"]["schedule"] = StaggeredCollectionSchedule(bilibili_dynamics_interval, offset)
    return schedule

app = Celery("tracker", broker=os.getenv("CELERY_BROKER_URL", "redis://127.0.0.1:56379/0"))
schedule = scheduled_collections(
    int(os.getenv("TRACKER_ARKNIGHTS_INTERVAL_SECONDS", "1800")),
    int(os.getenv("TRACKER_ENDFIELD_INTERVAL_SECONDS", "1800")),
    int(os.getenv("TRACKER_STARRAIL_INTERVAL_SECONDS", "1800")),
    int(os.getenv("TRACKER_ZZZ_INTERVAL_SECONDS", "1800")),
    int(os.getenv("TRACKER_GENSHIN_INTERVAL_SECONDS", "1800")),
    int(os.getenv("TRACKER_WUWA_INTERVAL_SECONDS", "1800")),
    int(os.getenv("TRACKER_RE1999_INTERVAL_SECONDS", "1800")),
    int(os.getenv("TRACKER_NTE_INTERVAL_SECONDS", "1800")),
    re1999_weibo_interval=int(os.getenv("TRACKER_RE1999_WEIBO_INTERVAL_SECONDS", "1800")),
    launch_discovery_interval=int(os.getenv("TRACKER_LAUNCH_DISCOVERY_INTERVAL_SECONDS", "21600")),
    silverpalace_interval=int(os.getenv("TRACKER_SILVERPALACE_INTERVAL_SECONDS", "1800")),
    taptap_launches_interval=int(os.getenv("TRACKER_TAPTAP_LAUNCHES_INTERVAL_SECONDS", "3600")),
    bilibili_livestreams_interval=int(os.getenv("TRACKER_BILIBILI_LIVESTREAMS_INTERVAL_SECONDS", "1800")),
    sra_interval=int(os.getenv("TRACKER_SRA_INTERVAL_SECONDS", "3600")),
    bilibili_dynamics_interval=int(os.getenv("TRACKER_BILIBILI_DYNAMICS_INTERVAL_SECONDS", "7200")),
    promilia_interval=int(os.getenv("TRACKER_PROMILIA_INTERVAL_SECONDS", "1800")),
    gacha_core_interval=int(os.getenv("TRACKER_GACHA_CORE_INTERVAL_SECONDS", "3600")),
    ffxiv_interval=int(os.getenv("TRACKER_FFXIV_INTERVAL_SECONDS", "1800")),
    community_forecast_interval=int(os.getenv("TRACKER_COMMUNITY_FORECAST_INTERVAL_SECONDS", "7200")),
    starrail_special_interval=int(os.getenv("TRACKER_STARRAIL_SPECIAL_INTERVAL_SECONDS", "1800")),
)
for source_key in paused_collection_sources():
    schedule.pop(source_key + "-archive", None)
if "taptap-cn-launches-archive" in schedule:
    schedule["taptap-launches-auto-review"] = {
        "task": "workers.tasks.review_taptap_launches", "schedule": 300, "options": {"expires": 300},
    }
if "bilibili-cn-livestreams-archive" in schedule:
    schedule["bilibili-livestreams-auto-review"] = {
        "task": "workers.tasks.review_bilibili_livestreams", "schedule": 300, "options": {"expires": 300},
    }
if "promilia-cn-archive" in schedule:
    schedule["promilia-auto-review"] = {
        "task": "workers.tasks.review_promilia", "schedule": 300, "options": {"expires": 300},
    }
if "ffxiv-cn-archive" in schedule:
    schedule["ffxiv-auto-review"] = {
        "task": "workers.tasks.review_ffxiv", "schedule": 300, "options": {"expires": 300},
    }
if "gacha-core-cn-archive" in schedule:
    schedule["gacha-core-auto-review"] = {
        "task": "workers.tasks.review_gacha_core", "schedule": 300, "options": {"expires": 300},
    }
    schedule["gacha-core-self-check"] = {
        "task": "workers.tasks.self_check_gacha_core", "schedule": 21600, "options": {"expires": 21600},
    }
if "silverpalace-cn-launch-archive" in schedule:
    schedule["silverpalace-auto-review"] = {
        "task": "workers.tasks.review_silverpalace", "schedule": 300, "options": {"expires": 300},
    }
if "arknights-cn-archive" in schedule:
    schedule["arknights-auto-review"] = {
        "task": "workers.tasks.review_arknights", "schedule": 300, "options": {"expires": 300},
    }
if "endfield-cn-archive" in schedule:
    schedule["endfield-auto-review"] = {
        "task": "workers.tasks.review_endfield", "schedule": 300, "options": {"expires": 300},
    }
if "genshin-cn-archive" in schedule:
    schedule["genshin-auto-review"] = {
        "task": "workers.tasks.review_genshin", "schedule": 300, "options": {"expires": 300},
    }
    schedule["genshin-link-sync"] = {
        "task": "workers.tasks.sync_genshin_links", "schedule": 1800, "options": {"expires": 1800},
    }
for cn_game, source in (
    ("wuwa", WUWA_SOURCE), ("re1999", RE1999_SOURCE),
    ("re1999_weibo", RE1999_WEIBO_SOURCE), ("nte", NTE_SOURCE),
):
    if source["source_key"] + "-archive" in schedule:
        schedule[cn_game + "-auto-review"] = {
            "task": "workers.tasks.review_cn_game", "args": (cn_game,),
            "schedule": 300, "options": {"expires": 300},
        }
for game, source in MIHOYO_SOURCES.items():
    if source["source_key"] + "-archive" in schedule:
        schedule[game + "-auto-review"] = {
            "task": "workers.tasks.review_mihoyo", "args": (game,),
            "schedule": 300, "options": {"expires": 300},
        }
for game_id, source in SRA_SOURCES.items():
    if source["source_key"] + "-archive" in schedule:
        schedule["sra-" + game_id + "-auto-review"] = {
            "task": "workers.tasks.review_sra", "args": (game_id,),
            "schedule": 300, "options": {"expires": 300},
        }
for game_key, source in BILIBILI_DYNAMIC_SOURCES.items():
    if source["source_key"] + "-archive" in schedule:
        schedule["bili-dyn-" + game_key + "-auto-review"] = {
            "task": "workers.tasks.review_bilibili_dynamics", "args": (game_key,),
            "schedule": 300, "options": {"expires": 300},
        }
if os.getenv("TRACKER_R2_BUCKET"):
    schedule["archive-announcement-snapshots"] = {
        "task": "workers.tasks.archive_snapshots",
        "schedule": 60,
        "options": {"expires": 60},
    }
schedule["complete-automatic-review"] = {
    "task": "workers.tasks.complete_review", "schedule": 300, "options": {"expires": 300},
}
if os.getenv("TRACKER_OCR_ENABLED", "").lower() in ("1", "true", "yes"):
    schedule["ocr-media-revisions"] = {
        "task": "workers.tasks.ocr_media",
        "schedule": 300,
        "options": {"expires": 300},
    }
if (
    os.getenv("TRACKER_LLM_AUTO_EXTRACT", "").lower() in ("1", "true", "yes")
    and os.getenv("TRACKER_LLM_BASE_URL")
    and os.getenv("TRACKER_LLM_API_KEY")
    and os.getenv("TRACKER_LLM_MODEL")
):
    schedule["llm-extract-uncovered"] = {
        "task": "workers.tasks.extract_llm_pending",
        "schedule": 900,
        "options": {"expires": 900},
    }
app.conf.update(
    accept_content=["json"], task_serializer="json", task_ignore_result=True,
    timezone="Asia/Shanghai",
    beat_schedule=schedule,
)


@app.task
def review_arknights():
    engine = make_engine()
    try:
        result = run_auto_review(engine)
        story = run_story_version_review(engine)
        return {**result, "story_versions_published": story["published"], "story_versions_needing_review": story["needs_review"]}
    finally:
        engine.dispose()


@app.task
def review_endfield():
    engine = make_engine()
    try:
        return run_endfield_review(engine)
    finally:
        engine.dispose()


@app.task
def review_mihoyo(game):
    engine = make_engine()
    try:
        return run_mihoyo_review(engine, game)
    finally:
        engine.dispose()


@app.task
def sync_genshin_links():
    engine = make_engine()
    try:
        return resolve_genshin_links(engine)
    finally:
        engine.dispose()


@app.task
def review_genshin():
    engine = make_engine()
    try:
        return run_genshin_review(engine)
    finally:
        engine.dispose()


@app.task
def review_cn_game(game):
    engine = make_engine()
    try:
        return run_cn_game_review(engine, game)
    finally:
        engine.dispose()


@app.task
def review_taptap_launches():
    engine = make_engine()
    try:
        return run_taptap_launch_review(engine)
    finally:
        engine.dispose()


@app.task
def review_bilibili_livestreams():
    engine = make_engine()
    try:
        return run_bilibili_livestream_review(engine)
    finally:
        engine.dispose()


@app.task
def complete_review():
    from apps.api.admin import _list_forecast_candidates
    from apps.api.main import upcoming_previews

    engine = make_engine()
    try:
        result = complete_unreviewed(engine)
        previews = upcoming_previews()
        with Session(engine) as db, db.begin():
            _list_forecast_candidates(db, previews)
        return result
    finally:
        engine.dispose()


@app.task
def review_silverpalace():
    engine = make_engine()
    try:
        result = review_launch_source(engine, SILVERPALACE_SOURCE)
        banners = review_silverpalace_banners(engine, SILVERPALACE_SOURCE)
        return {key: value + banners[key] for key, value in result.items()}
    finally:
        engine.dispose()


@app.task(soft_time_limit=540, time_limit=600)
def ocr_media():
    engine = make_engine()
    try:
        return ocr_pending_revisions(engine, limit=3)
    finally:
        engine.dispose()


@app.task
def extract_llm_pending():
    engine = make_engine()
    try:
        return extract_uncovered_revisions(engine, os.getenv("TRACKER_LLM_MODEL"), limit=3)
    finally:
        engine.dispose()


@app.task
def archive_snapshots():
    storage = ObjectArchive.from_env()
    if storage is None:
        return {"status": "disabled"}
    engine = make_engine()
    try:
        return archive_pending(engine, storage)
    finally:
        engine.dispose()
        storage.client.close()


@app.task
def review_gacha_core():
    engine = make_engine()
    try:
        return run_gacha_core_review(engine)
    finally:
        engine.dispose()


@app.task
def self_check_gacha_core():
    return run_gacha_core_self_check()


@app.task
def review_promilia():
    engine = make_engine()
    try:
        return run_promilia_review(engine)
    finally:
        engine.dispose()


@app.task
def review_ffxiv():
    engine = make_engine()
    try:
        return run_ffxiv_review(engine)
    finally:
        engine.dispose()


@app.task
def review_sra(game_id):
    engine = make_engine()
    try:
        return run_sra_review(engine, game_id)
    finally:
        engine.dispose()


@app.task
def review_bilibili_dynamics(game_key):
    engine = make_engine()
    try:
        return run_bilibili_dynamics_review(engine, game_key)
    finally:
        engine.dispose()


@app.task(bind=True, max_retries=MAX_RETRIES)
def ingest_feed(self, location, *, trigger="queued", **source):
    if trigger == "scheduled" and source["source_key"] in paused_collection_sources():
        return {"status": "skipped", "reason": "source_paused"}
    engine = make_engine()
    try:
        task_id = self.request.id or str(uuid4())
        run_id = start_run(engine, source["source_key"], task_id, self.request.retries + 1, trigger)
        if run_id is None:
            return {"status": "skipped"}
        if source["source_key"] in BILIBILI_DYNAMIC_KEYS:
            cutoff = timestamp(datetime.now(timezone.utc) - BILIBILI_COOLDOWN)
            with Session(engine) as db:
                cooling_down = db.scalar(select(CollectionRun.id).where(
                    CollectionRun.source_key.in_(BILIBILI_DYNAMIC_KEYS),
                    CollectionRun.error_code == "http_412",
                    CollectionRun.finished_at > cutoff,
                ).limit(1)) is not None
            if cooling_down:
                finish_run(engine, run_id, "skipped", error_code="bilibili_cooldown")
                return {"status": "skipped", "reason": "bilibili_cooldown"}
        can_retry = not self.request.called_directly and self.request.retries < self.max_retries
        try:
            return collect(engine, run_id, location, source, can_retry=can_retry)
        except CollectionFailed as error:
            if not (error.retryable and can_retry):
                raise
            try:
                raise self.retry(exc=error, countdown=15 * 2 ** self.request.retries, expires=None)
            except Retry:
                raise
            except Exception:
                finish_run(engine, run_id, "failed", prior="retrying", error_code="retry_dispatch")
                raise
    finally:
        engine.dispose()
