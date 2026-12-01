import argparse
from uuid import uuid4

from apps.api.db import make_engine
from workers.collection_runs import CollectionFailed, collect, start_run
from workers.collectors.arknights import ARKNIGHTS_SOURCE


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("location", nargs="?")
    parser.add_argument("--arknights", action="store_true", help="归档明日方舟国服官网公告")
    parser.add_argument("--source-key")
    parser.add_argument("--source-name")
    parser.add_argument("--game")
    parser.add_argument("--source-url")
    parser.add_argument("--publish-structured", action="store_true")
    parser.add_argument("--queue", action="store_true")
    args = vars(parser.parse_args())
    queue = args.pop("queue")
    location = args.pop("location")
    arknights = args.pop("arknights")
    source_fields = ("source_key", "source_name", "game", "source_url")
    if arknights:
        if location or args["publish_structured"] or any(args[key] is not None for key in source_fields):
            parser.error("--arknights 使用固定官网来源，来源参数和样例发布选项不可同时使用")
        args.update(ARKNIGHTS_SOURCE)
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
