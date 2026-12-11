import argparse
from uuid import uuid4

from apps.api.community_forecasts import FEEDS
from apps.api.db import make_engine
from workers.collection_runs import CollectionFailed, collect, start_run
from workers.collectors.arknights import ARKNIGHTS_SOURCE
from workers.collectors.bilibili_dynamics import BILIBILI_DYNAMIC_SOURCES
from workers.collectors.bilibili_livestreams import BILIBILI_LIVESTREAM_SOURCE
from workers.collectors.endfield import ENDFIELD_SOURCE
from workers.collectors.ffxiv import FFXIV_SOURCE
from workers.collectors.gacha_core import GACHA_CORE_SOURCE
from workers.collectors.genshin import GENSHIN_SOURCE
from workers.collectors.launch_calendar import DISCOVERY_SOURCE
from workers.collectors.mihoyo import MIHOYO_SOURCES
from workers.collectors.nte import NTE_SOURCE
from workers.collectors.promilia import PROMILIA_SOURCE
from workers.collectors.re1999 import RE1999_SOURCE
from workers.collectors.re1999_weibo import RE1999_WEIBO_SOURCE
from workers.collectors.silverpalace import SILVERPALACE_SOURCE
from workers.collectors.sra import SRA_SOURCES
from workers.collectors.taptap_launches import TAPTAP_LAUNCH_SOURCE
from workers.collectors.wuwa import WUWA_SOURCE


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("location", nargs="?")
    official = parser.add_mutually_exclusive_group()
    official.add_argument("--arknights", dest="official", action="store_const", const="arknights",
                          help="归档明日方舟国服官网公告")
    official.add_argument("--endfield", dest="official", action="store_const", const="endfield",
                          help="归档明日方舟：终末地国服官网公告")
    official.add_argument("--genshin", dest="official", action="store_const", const="genshin",
                          help="归档原神国服游戏内公告")
    official.add_argument("--wuwa", dest="official", action="store_const", const="wuwa",
                          help="归档鸣潮国服官网公告")
    official.add_argument("--re1999", dest="official", action="store_const", const="re1999",
                          help="归档重返未来：1999国服官网公告")
    official.add_argument("--re1999-weibo", dest="official", action="store_const", const="re1999_weibo",
                          help="归档重返未来：1999官方微博，可传入一条新浪文章链接")
    official.add_argument("--launch-discovery", dest="official", action="store_const", const="launch_discovery",
                          help="从好游快爆发现国服新游")
    official.add_argument("--silverpalace-launch", dest="official", action="store_const", const="silverpalace_launch",
                          help="归档白银之城官方开服公告")
    official.add_argument("--nte", dest="official", action="store_const", const="nte",
                          help="归档异环国服官网公告")
    official.add_argument("--ffxiv", dest="official", action="store_const", const="ffxiv",
                          help="归档最终幻想14国服官网公告")
    official.add_argument("--promilia", dest="official", action="store_const", const="promilia",
                          help="归档蓝色星原：旅谣国服官网公告")
    official.add_argument("--taptap-launches", dest="official", action="store_const", const="taptap_launches",
                          help="归档 TapTap 国服二游新游开服日历")
    official.add_argument("--bilibili-livestreams", dest="official", action="store_const", const="bilibili_livestreams",
                          help="归档 B 站官方号前瞻直播预约")
    official.add_argument("--gacha-core", dest="official", action="store_const", const="gacha_core",
                          help="通过 gacha-calendar-core 引擎同步卡池并记录健康状态")
    official.add_argument("--community-forecast", dest="official", choices=sorted(FEEDS),
                          help="同步白名单社区预测及原文证据")
    for key, source in MIHOYO_SOURCES.items():
        official.add_argument("--" + key, dest="official", action="store_const", const=key,
                              help="归档" + source["source_name"] + "公告")
    for key, source in SRA_SOURCES.items():
        official.add_argument("--sra-" + key, dest="official", action="store_const", const="sra_" + key,
                              help="归档" + source["source_name"])
    for key, source in BILIBILI_DYNAMIC_SOURCES.items():
        official.add_argument("--bili-dyn-" + key, dest="official", action="store_const", const="bili_dyn_" + key,
                              help="归档" + source["source_name"])
    parser.add_argument("--source-key")
    parser.add_argument("--source-name")
    parser.add_argument("--game")
    parser.add_argument("--source-url")
    parser.add_argument("--publish-structured", action="store_true")
    parser.add_argument("--queue", action="store_true")
    args = vars(parser.parse_args())
    queue = args.pop("queue")
    location = args.pop("location")
    official = args.pop("official")
    source_fields = ("source_key", "source_name", "game", "source_url")
    if official:
        if ((location and official not in {"re1999_weibo", "arknights"}) or args["publish_structured"]
                or any(args[key] is not None for key in source_fields)):
            parser.error("固定来源选项不可与来源参数或样例发布选项同时使用")
        sources = {
            "arknights": ARKNIGHTS_SOURCE, "endfield": ENDFIELD_SOURCE, "genshin": GENSHIN_SOURCE,
            "taptap_launches": TAPTAP_LAUNCH_SOURCE, "bilibili_livestreams": BILIBILI_LIVESTREAM_SOURCE,
            "gacha_core": GACHA_CORE_SOURCE,
            "wuwa": WUWA_SOURCE, "re1999": RE1999_SOURCE, "re1999_weibo": RE1999_WEIBO_SOURCE,
            "launch_discovery": DISCOVERY_SOURCE, "silverpalace_launch": SILVERPALACE_SOURCE,
            "nte": NTE_SOURCE, "ffxiv": FFXIV_SOURCE, "promilia": PROMILIA_SOURCE, **MIHOYO_SOURCES,
            **{"sra_" + k: v for k, v in SRA_SOURCES.items()},
            **{"bili_dyn_" + k: v for k, v in BILIBILI_DYNAMIC_SOURCES.items()},
            **{key: feed.source for key, feed in FEEDS.items()},
        }
        args.update(sources[official])
    elif not location or not all(args[key] for key in source_fields):
        parser.error("RSS 采集需要位置及全部来源参数")
    if queue:
        from workers.tasks import ingest_feed
        print(ingest_feed.delay(location, **args).id)
    else:
        engine = make_engine()
        try:
            run_id = start_run(engine, args["source_key"], str(uuid4()), 1, "manual")
            print(collect(engine, run_id, location, args, can_retry=False)
                  if run_id is not None else {"status": "skipped"})
        except (CollectionFailed, ValueError) as error:
            parser.exit(1, f"{error}\n")
        finally:
            engine.dispose()


if __name__ == "__main__":
    main()
