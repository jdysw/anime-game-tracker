import argparse

from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy.orm import Session

from apps.api.db import make_engine
from apps.api.models import AnnouncementRevision
from workers.snapshot_archive import ObjectArchive, archive_pending, archive_status, snapshot_key, snapshot_payload


def main():
    parser = argparse.ArgumentParser(description="管理公告快照的 R2 副本")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="查看已归档、待归档和失败数")
    flush = commands.add_parser("flush", help="归档当前可处理的数据库快照")
    flush.add_argument("--limit", type=int, choices=range(1, 101), default=20, metavar="1–100")
    verify = commands.add_parser("verify", help="比对已归档对象和数据库快照")
    verify.add_argument("revision_id", type=int)
    args = parser.parse_args()
    engine = make_engine()
    storage = None
    try:
        if args.command == "status":
            with Session(engine) as db:
                print(archive_status(db))
            return
        storage = ObjectArchive.from_env()
        if storage is None:
            raise ValueError("尚未配置 R2")
        if args.command == "flush":
            result = archive_pending(engine, storage, limit=args.limit)
            print(result)
            if result["failed"]:
                parser.exit(1)
            return
        with Session(engine) as db:
            revision = db.get(AnnouncementRevision, args.revision_id)
            if revision is None or revision.archive_key is None:
                raise ValueError("此快照没有已核验的归档对象")
            key = revision.archive_key
            payload = snapshot_payload(db, revision.id)
        if key != snapshot_key(payload):
            raise ValueError("数据库归档键与快照内容不一致")
        storage.verify(key, payload)
        print({"revision_id": args.revision_id, "archive_key": key, "verified": True})
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    except (BotoCoreError, ClientError):
        parser.exit(1, "无法读取 R2 对象，请检查端点和凭据。\n")
    finally:
        engine.dispose()
        if storage:
            storage.client.close()


if __name__ == "__main__":
    main()
