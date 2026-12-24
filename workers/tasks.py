from contextlib import contextmanager
import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from celery import Celery
from celery.exceptions import Retry
from celery.schedules import schedstate, schedule as IntervalSchedule
from celery.signals import worker_process_init, worker_process_shutdown
from sqlalchemy import select
from sqlalchemy.orm import Session

from workers.collector_registry import GROUPS, TAPTAP_KEYS, review_jobs, task_queue
from apps.api.db import make_engine
from apps.api.models import CollectionRun
from apps.api.response_cache import bump_public_cache_version
from workers.collection_config import paused_collection_sources
from workers.collection_runs import CollectionFailed, collect, finish_run, start_run, timestamp
from workers.collectors.bilibili_dynamics import BILIBILI_DYNAMIC_SOURCES
from workers.collectors.gacha_core import run_gacha_core_self_check
from workers.genshin_links import sync_genshin_links as resolve_genshin_links
from workers.review_completion import complete_unreviewed
from workers.review_registry import run_reviewer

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


def scheduled_collections(interval=0, endfield_interval=0, starrail_interval=0, zzz_interval=0,
                          genshin_interval=0, wuwa_interval=0, re1999_interval=0, nte_interval=0,
                          **additional):
    intervals = dict(arknights=interval, endfield=endfield_interval, starrail=starrail_interval,
                     zzz=zzz_interval, genshin=genshin_interval, wuwa=wuwa_interval,
                     re1999=re1999_interval, nte=nte_interval)
    allowed = {group.key + "_interval" for group in GROUPS} - {key + "_interval" for key in intervals}
    if unknown := additional.keys() - allowed:
        raise TypeError(f"Unknown interval: {sorted(unknown)}")
    intervals.update({key.removesuffix("_interval"): value for key, value in additional.items()})
    return collection_schedule(intervals)


def collection_schedule(intervals):
    bilibili_dynamics_interval = intervals.get("bilibili_dynamics", 0)
    schedule = {}
    entries = ((source, intervals.get(group.key, 0)) for group in GROUPS for source in group.sources)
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
schedule = collection_schedule({group.key: group.interval() for group in GROUPS})
for source_key in paused_collection_sources():
    schedule.pop(source_key + "-archive", None)
for source, name, task, args, seconds in review_jobs():
    if source["source_key"] + "-archive" in schedule:
        schedule[name] = {
            "task": "workers.tasks." + task, "args": args,
            "schedule": seconds, "options": {"expires": seconds},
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
schedule["calendar-quality"] = {
    "task": "workers.tasks.check_calendar_quality", "schedule": 1800, "options": {"expires": 1800},
}
app.conf.update(
    worker_prefetch_multiplier=1,
    task_routes=(task_queue,) if os.getenv("TRACKER_SPLIT_QUEUES") == "1" else (),
    accept_content=["json"], task_serializer="json", task_ignore_result=True,
    timezone="Asia/Shanghai",
    beat_schedule=schedule,
)


_WORKER_ENGINE = None


@worker_process_init.connect
def _init_worker_engine(**_kwargs):
    global _WORKER_ENGINE
    _WORKER_ENGINE = make_engine()


@worker_process_shutdown.connect
def _shutdown_worker_engine(**_kwargs):
    global _WORKER_ENGINE
    if _WORKER_ENGINE is not None:
        _WORKER_ENGINE.dispose()
        _WORKER_ENGINE = None


@contextmanager
def _task_engine(*, invalidate_cache: bool = False):
    if _WORKER_ENGINE is not None:
        yield _WORKER_ENGINE
        if invalidate_cache:
            bump_public_cache_version()
        return
    engine = make_engine()
    try:
        yield engine
    finally:
        engine.dispose()
    if invalidate_cache:
        bump_public_cache_version()


@app.task
def run_registered_review(reviewer_key: str, *args):
    with _task_engine(invalidate_cache=True) as engine:
        return run_reviewer(reviewer_key, engine, *args)


@app.task
def review_arknights():
    return run_registered_review("arknights")


@app.task
def review_endfield():
    return run_registered_review("endfield")


@app.task
def review_mihoyo(game):
    return run_registered_review("mihoyo", game)


@app.task
def sync_genshin_links():
    with _task_engine(invalidate_cache=True) as engine:
        return resolve_genshin_links(engine)


@app.task
def review_genshin():
    return run_registered_review("genshin")


@app.task
def review_cn_game(game):
    return run_registered_review("cn_game", game)


@app.task
def review_taptap_launches():
    return run_registered_review("taptap_launches")


@app.task
def review_bilibili_livestreams():
    return run_registered_review("bilibili_livestreams")


@app.task
def complete_review():
    from apps.api.admin import _list_forecast_candidates
    from apps.api.preview_queries import read_upcoming_previews

    with _task_engine(invalidate_cache=True) as engine:
        result = complete_unreviewed(engine)
        with Session(engine) as db, db.begin():
            previews = read_upcoming_previews(db)
            _list_forecast_candidates(db, previews)
        return result


@app.task
def review_silverpalace():
    return run_registered_review("silverpalace")


@app.task(soft_time_limit=540, time_limit=600)
def ocr_media():
    from workers.ocr import ocr_pending_revisions

    with _task_engine() as engine:
        result = ocr_pending_revisions(engine, limit=3)
    if result.get("done", 0) > 0:
        bump_public_cache_version()
    return result


@app.task
def extract_llm_pending():
    from workers.extract_cli import extract_uncovered_revisions

    with _task_engine() as engine:
        return extract_uncovered_revisions(engine, os.getenv("TRACKER_LLM_MODEL"), limit=3)


@app.task
def archive_snapshots():
    from workers.snapshot_archive import ObjectArchive, archive_pending

    storage = ObjectArchive.from_env()
    if storage is None:
        return {"status": "disabled"}
    try:
        with _task_engine() as engine:
            return archive_pending(engine, storage)
    finally:
        storage.client.close()


@app.task
def review_gacha_core():
    return run_registered_review("gacha_core")


@app.task
def self_check_gacha_core():
    with _task_engine() as engine:
        return run_gacha_core_self_check(engine=engine)


@app.task
def review_promilia():
    return run_registered_review("promilia")


@app.task
def review_ffxiv():
    return run_registered_review("ffxiv")


@app.task
def review_sra(game_id):
    return run_registered_review("sra", game_id)


@app.task
def review_bilibili_dynamics(game_key):
    return run_registered_review("bilibili_dynamics", game_key)


@app.task(bind=True, max_retries=MAX_RETRIES)
def ingest_feed(self, location, *, trigger="queued", **source):
    if trigger == "scheduled" and source["source_key"] in paused_collection_sources():
        return {"status": "skipped", "reason": "source_paused"}
    with _task_engine() as engine:
        if trigger == "scheduled" and source["source_key"] in TAPTAP_KEYS:
            # Retry a blocked public page at most once per six hours, without hiding its failure.
            with Session(engine) as db:
                last = db.scalar(select(CollectionRun).where(
                    CollectionRun.source_key == source["source_key"],
                    CollectionRun.status.in_(("succeeded", "failed")),
                ).order_by(CollectionRun.id.desc()).limit(1))
                if (last and last.error_code in ("http_405", "http_403", "page_unavailable")
                        and last.finished_at and last.finished_at > timestamp(datetime.now(timezone.utc) - timedelta(hours=6))):
                    return {"status": "skipped", "reason": "page_cooldown"}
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


@app.task
def check_calendar_quality():
    import logging
    from workers.quality import quality_issues
    from workers.collection_status import coverage_gaps
    from workers.reservation_status import missing_reservations

    with _task_engine() as engine:
        with Session(engine) as db:
            issues = quality_issues(db, datetime.now(timezone.utc))
            issues.extend((gap["game"], "missing_version") for gap in coverage_gaps(db))
            issues.extend(("livestream", f"verify:{item['id']}") for item in missing_reservations(db))
        if issues:
            logging.getLogger(__name__).warning("calendar_quality issues=%s", issues)
        return len(issues)
