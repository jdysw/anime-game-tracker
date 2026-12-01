import argparse

from apps.api.db import make_engine
from workers.publishers.ingest import ingest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("location")
    parser.add_argument("--source-key", required=True)
    parser.add_argument("--source-name", required=True)
    parser.add_argument("--game", required=True)
    parser.add_argument("--source-url", required=True)
    parser.add_argument("--publish-structured", action="store_true")
    parser.add_argument("--queue", action="store_true")
    args = vars(parser.parse_args())
    queue = args.pop("queue")
    location = args.pop("location")
    if queue:
        from workers.tasks import ingest_feed
        print(ingest_feed.delay(location, **args).id)
    else:
        engine = make_engine()
        try:
            print(ingest(engine, location, **args))
        finally:
            engine.dispose()


if __name__ == "__main__":
    main()
