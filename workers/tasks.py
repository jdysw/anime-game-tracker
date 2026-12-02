import os
from uuid import uuid4

from celery import Celery
from celery.exceptions import Retry

from apps.api.db import make_engine
from workers.collection_runs import CollectionFailed, collect, finish_run, start_run
from workers.arknights_auto import run_auto_review
from workers.collectors.arknights import ARKNIGHTS_SOURCE
from workers.snapshot_archive import ObjectArchive, archive_pending

MAX_RETRIES = 3


def scheduled_collections(interval):
    if interval == 0:
        return {}
    if interval < 60:
        raise ValueError("官网采集间隔须为 0 或至少 60 秒")
    return {
        "arknights-cn-archive": {
            "task": "workers.tasks.ingest_feed",
            "schedule": interval,
            "args": (None,),
            "kwargs": {"trigger": "scheduled", **ARKNIGHTS_SOURCE},
            "options": {"expires": interval},
        },
    }

app = Celery("tracker", broker=os.getenv("CELERY_BROKER_URL", "redis://127.0.0.1:56379/0"))
schedule = scheduled_collections(int(os.getenv("TRACKER_ARKNIGHTS_INTERVAL_SECONDS", "1800")))
if schedule:
    schedule["arknights-auto-review"] = {
        "task": "workers.tasks.review_arknights", "schedule": 300, "options": {"expires": 300},
    }
if os.getenv("TRACKER_R2_BUCKET"):
    schedule["archive-announcement-snapshots"] = {
        "task": "workers.tasks.archive_snapshots",
        "schedule": 60,
        "options": {"expires": 60},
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
        return run_auto_review(engine)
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


@app.task(bind=True, max_retries=MAX_RETRIES)
def ingest_feed(self, location, *, trigger="queued", **source):
    engine = make_engine()
    try:
        task_id = self.request.id or str(uuid4())
        run_id = start_run(engine, source["source_key"], task_id, self.request.retries + 1, trigger)
        if run_id is None:
            return {"status": "skipped"}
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
