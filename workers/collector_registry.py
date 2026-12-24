"""Polling intervals, source adapters, review schedules and worker routes."""
import os
from dataclasses import dataclass
from workers.collectors.community_forecasts import read_community_forecasts

from apps.api.community_forecasts import FEEDS
from workers.collectors.arknights import ARKNIGHTS_SOURCE, read_arknights_news
from workers.collectors.bilibili_dynamics import BILIBILI_DYNAMIC_SOURCES, read_bilibili_dynamics
from workers.collectors.bilibili_livestreams import BILIBILI_LIVESTREAM_SOURCE, read_bilibili_livestreams
from workers.collectors.endfield import ENDFIELD_SOURCE, read_endfield_news
from workers.collectors.ffxiv import FFXIV_SOURCE, read_ffxiv_news
from workers.collectors.gacha_core import GACHA_CORE_SOURCE, read_gacha_core
from workers.collectors.genshin import GENSHIN_SOURCE, read_genshin_news
from workers.collectors.launch_calendar import DISCOVERY_SOURCE, TEST_CALENDAR, discover_17173, discover_launches
from workers.collectors.mihoyo import MIHOYO_SOURCES, read_mihoyo_news
from workers.collectors.starrail_special import SOURCE as STARRAIL_SPECIAL_SOURCE, read_starrail_special
from workers.collectors.nte import NTE_SOURCE, read_nte_news
from workers.collectors.promilia import PROMILIA_SOURCE, read_promilia_news
from workers.collectors.re1999 import RE1999_SOURCE, read_re1999_news
from workers.collectors.re1999_weibo import RE1999_WEIBO_SOURCE, read_re1999_weibo
from workers.collectors.silverpalace import SILVERPALACE_SOURCE, read_silverpalace_launch
from workers.collectors.sra import SRA_SOURCES, read_sra_activities
from workers.collectors.taptap_launches import TAPTAP_LAUNCH_SOURCE, read_taptap_launches
from workers.collectors.wuwa import WUWA_SOURCE, read_wuwa_news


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
    CollectorGroup("calendar_17173", 21600, (TEST_CALENDAR,)),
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


TAPTAP_KEYS = {TAPTAP_LAUNCH_SOURCE["source_key"]} | {
    key for key, feed in FEEDS.items() if feed.parser == "taptap_moment"
}
SOURCE_INDEX = {source["source_key"]: source for group in GROUPS for source in group.sources}


DISCOVERY = {"calendar_17173": discover_17173, "launch_discovery": discover_launches}
READERS = {
    "endfield": read_endfield_news, "genshin": read_genshin_news, "wuwa": read_wuwa_news,
    "re1999": read_re1999_news, "taptap_launches": read_taptap_launches,
    "bilibili_livestreams": read_bilibili_livestreams, "gacha_core": read_gacha_core,
    "promilia": read_promilia_news, "nte": read_nte_news, "ffxiv": read_ffxiv_news,
}
PARAMETERIZED = {
    **{k: (read_mihoyo_news, k) for k in MIHOYO_SOURCES},
    **{v["collector"]: (read_sra_activities, k) for k, v in SRA_SOURCES.items()},
    **{v["collector"]: (read_bilibili_dynamics, k) for k, v in BILIBILI_DYNAMIC_SOURCES.items()},
}


async def read_collector(collector, source_key, location, engine, skipped_articles):
    if collector == "arknights":
        return await read_arknights_news(article_url=location) if location else await read_arknights_news()
    if collector == "re1999_weibo":
        return await read_re1999_weibo(article_url=location, skipped_articles=skipped_articles)
    if collector == "silverpalace_launch":
        return await read_silverpalace_launch(skipped_articles=skipped_articles)
    if collector == "community_forecasts":
        return await read_community_forecasts(source_key)
    if collector == "starrail_special":
        return await read_starrail_special(engine)
    if collector == "gacha_core":
        return await read_gacha_core(engine=engine)
    if collector in PARAMETERIZED:
        reader, arg = PARAMETERIZED[collector]
        return await reader(arg)
    if collector not in READERS:
        raise ValueError(f"未知采集器: {collector}")
    return await READERS[collector]()


def review_jobs():
    for source, name in (
        (TAPTAP_LAUNCH_SOURCE, "taptap_launches"), (BILIBILI_LIVESTREAM_SOURCE, "bilibili_livestreams"),
        (PROMILIA_SOURCE, "promilia"), (FFXIV_SOURCE, "ffxiv"), (GACHA_CORE_SOURCE, "gacha_core"),
        (SILVERPALACE_SOURCE, "silverpalace"), (ARKNIGHTS_SOURCE, "arknights"),
        (ENDFIELD_SOURCE, "endfield"), (GENSHIN_SOURCE, "genshin"),
    ):
        yield source, name.replace("_", "-") + "-auto-review", "review_" + name, (), 300
    yield GACHA_CORE_SOURCE, "gacha-core-self-check", "self_check_gacha_core", (), 21600
    yield GENSHIN_SOURCE, "genshin-link-sync", "sync_genshin_links", (), 1800
    for source in (WUWA_SOURCE, RE1999_SOURCE, RE1999_WEIBO_SOURCE, NTE_SOURCE):
        key = source["collector"]
        yield source, key + "-auto-review", "review_cn_game", (key,), 300
    for sources, prefix, task in ((MIHOYO_SOURCES, "", "review_mihoyo"),
                                  (SRA_SOURCES, "sra-", "review_sra"),
                                  (BILIBILI_DYNAMIC_SOURCES, "bili-dyn-", "review_bilibili_dynamics")):
        for key, source in sources.items():
            yield source, prefix + key + "-auto-review", task, (key,), 300


def task_queue(name, args, kwargs, options, task=None, **extra):
    if name == "workers.tasks.ingest_feed":
        if kwargs.get("source_key") == GACHA_CORE_SOURCE["source_key"]:
            return {"queue": "heavy"}
        return {"queue": "celery"}
    if name.startswith("workers.tasks.review_") or name in {
        "workers.tasks.run_registered_review",
        "workers.tasks.complete_review",
        "workers.tasks.check_calendar_quality",
    }:
        return {"queue": "review"}
    if name in {"workers.tasks.ocr_media", "workers.tasks.self_check_gacha_core",
                "workers.tasks.extract_llm_pending", "workers.tasks.archive_snapshots"}:
        return {"queue": "heavy"}
    return None
