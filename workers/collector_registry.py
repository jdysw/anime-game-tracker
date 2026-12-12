"""One entry per polling interval, including multi-game feeds."""
import os
from dataclasses import dataclass

from apps.api.community_forecasts import FEEDS
from workers.collectors.arknights import ARKNIGHTS_SOURCE
from workers.collectors.bilibili_dynamics import BILIBILI_DYNAMIC_SOURCES
from workers.collectors.bilibili_livestreams import BILIBILI_LIVESTREAM_SOURCE
from workers.collectors.endfield import ENDFIELD_SOURCE
from workers.collectors.ffxiv import FFXIV_SOURCE
from workers.collectors.gacha_core import GACHA_CORE_SOURCE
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


@dataclass(frozen=True)
class CollectorGroup:
    key: str
    seconds: int
    sources: tuple[dict, ...]

    def interval(self):
        return int(os.getenv(f"TRACKER_{self.key.upper()}_INTERVAL_SECONDS", str(self.seconds)))


GROUPS = (
    CollectorGroup("arknights", 1800, (ARKNIGHTS_SOURCE,)),
    CollectorGroup("endfield", 1800, (ENDFIELD_SOURCE,)),
    CollectorGroup("starrail", 1800, (MIHOYO_SOURCES["starrail"],)),
    CollectorGroup("zzz", 1800, (MIHOYO_SOURCES["zzz"],)),
    CollectorGroup("genshin", 1800, (GENSHIN_SOURCE,)),
    CollectorGroup("wuwa", 1800, (WUWA_SOURCE,)),
    CollectorGroup("re1999", 1800, (RE1999_SOURCE,)),
    CollectorGroup("nte", 1800, (NTE_SOURCE,)),
    CollectorGroup("re1999_weibo", 1800, (RE1999_WEIBO_SOURCE,)),
    CollectorGroup("launch_discovery", 21600, (DISCOVERY_SOURCE,)),
    CollectorGroup("silverpalace", 1800, (SILVERPALACE_SOURCE,)),
    CollectorGroup("taptap_launches", 3600, (TAPTAP_LAUNCH_SOURCE,)),
    CollectorGroup("bilibili_livestreams", 1800, (BILIBILI_LIVESTREAM_SOURCE,)),
    CollectorGroup("sra", 3600, tuple(SRA_SOURCES.values())),
    CollectorGroup("bilibili_dynamics", 7200, tuple(BILIBILI_DYNAMIC_SOURCES.values())),
    CollectorGroup("promilia", 1800, (PROMILIA_SOURCE,)),
    CollectorGroup("gacha_core", 3600, (GACHA_CORE_SOURCE,)),
    CollectorGroup("ffxiv", 1800, (FFXIV_SOURCE,)),
    CollectorGroup("community_forecast", 7200, tuple(feed.source for feed in FEEDS.values())),
    CollectorGroup("starrail_special", 1800, (STARRAIL_SPECIAL_SOURCE,)),
)


def task_queue(name, args, kwargs, options, task=None, **extra):
    if name == "workers.tasks.ingest_feed":
        if kwargs.get("source_key") == GACHA_CORE_SOURCE["source_key"]:
            return {"queue": "heavy"}
        return {"queue": "celery"}
    if name.startswith("workers.tasks.review_") or name in {"workers.tasks.complete_review", "workers.tasks.check_calendar_quality"}:
        return {"queue": "review"}
    if name in {"workers.tasks.ocr_media", "workers.tasks.self_check_gacha_core",
                "workers.tasks.extract_llm_pending", "workers.tasks.archive_snapshots"}:
        return {"queue": "heavy"}
    return None
