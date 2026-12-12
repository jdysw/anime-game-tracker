from workers.collector_registry import GROUPS, GACHA_CORE_SOURCE, task_queue
from workers.tasks import collection_schedule


def test_registry_schedules_every_source_once():
    sources = [source for group in GROUPS for source in group.sources]
    entries = collection_schedule({group.key: group.seconds for group in GROUPS})
    assert len(entries) == len(sources)
    for source in sources:
        entry = entries[source["source_key"] + "-archive"]
        assert entry["kwargs"] == {"trigger": "scheduled", **source}


def test_heavy_collectors_do_not_block_review():
    def queue(task, **kwargs):
        return task_queue("workers.tasks." + task, (), kwargs, {})["queue"]

    assert queue("ingest_feed", source_key="genshin-cn") == "celery"
    assert queue("ingest_feed", **GACHA_CORE_SOURCE) == queue("ocr_media") == "heavy"
    assert queue("review_gacha_core") == queue("complete_review") == "review"


def test_quality_checks_skip_paused_sources_and_flag_old_success(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from apps.api.db import Base
    from apps.api.models import CollectionRun
    from workers import quality
    from workers.collector_registry import CollectorGroup

    now = datetime.now(timezone.utc)
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(quality, "paused_collection_sources", lambda: {"paused"})
    sources = tuple({"source_key": key} for key in ("fresh", "old", "paused", "new"))
    monkeypatch.setattr(quality, "GROUPS", (CollectorGroup("sample", 600, sources),))
    with Session(engine) as db:
        for key, minutes in (("fresh", 5), ("old", 40)):
            stamp = (now - timedelta(minutes=minutes)).isoformat()
            db.add(CollectionRun(task_id=key, attempt=1, source_key=key, trigger="scheduled",
                                 status="succeeded", started_at=stamp, finished_at=stamp))
        db.flush()
        assert quality.quality_issues(db, now) == [("old", "stale"), ("new", "no_success")]
