import os

import httpx
from celery import Celery

from apps.api.db import make_engine
from workers.publishers.ingest import ingest

app = Celery("tracker", broker=os.getenv("CELERY_BROKER_URL", "redis://127.0.0.1:56379/0"))
app.conf.update(accept_content=["json"], task_serializer="json", task_ignore_result=True)


@app.task(autoretry_for=(httpx.TransportError,), retry_backoff=True, retry_kwargs={"max_retries": 3})
def ingest_feed(location, **source):
    engine = make_engine()
    try:
        return ingest(engine, location, **source)
    finally:
        engine.dispose()
