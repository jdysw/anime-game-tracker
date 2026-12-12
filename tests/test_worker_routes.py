from workers.collector_registry import GROUPS, GACHA_CORE_SOURCE, task_queue
from workers.tasks import collection_schedule


def test_registry_schedules_every_source_once():
    sources = [source["source_key"] for group in GROUPS for source in group.sources]
    entries = collection_schedule({group.key: group.seconds for group in GROUPS})
    assert len(entries) == len(sources)
    assert {entry["kwargs"]["source_key"] for entry in entries.values()} == set(sources)


def test_heavy_collectors_do_not_block_review():
    def queue(task, **kwargs):
        return task_queue("workers.tasks." + task, (), kwargs, {})["queue"]

    assert queue("ingest_feed", source_key="genshin-cn") == "celery"
    assert queue("ingest_feed", **GACHA_CORE_SOURCE) == queue("ocr_media") == "heavy"
    assert queue("review_gacha_core") == queue("complete_review") == "review"
