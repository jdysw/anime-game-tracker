import logging

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from apps.api.models import KvSnapshot
from apps.api.time_utils import utc_now_iso

HEALTH_SNAPSHOT_KEY = "gacha_core:last_refresh"
SELFCHECK_SNAPSHOT_KEY = "gacha_core:last_self_check"


def save_kv_snapshot(engine, key: str, payload: dict) -> None:
    if engine is None:
        return
    insert = sqlite_insert if engine.dialect.name == "sqlite" else pg_insert
    now_iso = utc_now_iso()
    statement = insert(KvSnapshot).values(key=key, payload=payload, updated_at=now_iso)
    try:
        with Session(engine) as db, db.begin():
            db.execute(
                statement.on_conflict_do_update(
                    index_elements=["key"],
                    set_={"payload": statement.excluded.payload, "updated_at": statement.excluded.updated_at},
                )
            )
    except SQLAlchemyError:
        logging.getLogger(__name__).warning("Failed to persist kv snapshot %s", key, exc_info=True)


def load_kv_snapshot(db: Session, key: str) -> dict | None:
    try:
        row = db.get(KvSnapshot, key)
    except SQLAlchemyError:
        logging.getLogger(__name__).warning("Failed to read kv snapshot %s", key, exc_info=True)
        return None
    return row.payload if row is not None and isinstance(row.payload, dict) else None
