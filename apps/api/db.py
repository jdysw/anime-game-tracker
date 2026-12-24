import os
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase


def make_engine():
    url = os.getenv("DATABASE_URL")
    if not url:
        directory = Path(".data")
        directory.mkdir(exist_ok=True)
        url = f"sqlite:///{directory / 'tracker.db'}"
    engine = create_engine(url, pool_pre_ping=True)
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def configure_sqlite(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA busy_timeout=5000")
    return engine


class Base(DeclarativeBase):
    pass
