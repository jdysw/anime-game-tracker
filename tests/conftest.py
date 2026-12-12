import pytest

from apps.api.db import Base, make_engine


@pytest.fixture
def engine(tmp_path, monkeypatch):
    """Use one isolated database per test, also accessible to worker tasks."""
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'tracker.db'}")
    instance = make_engine()
    try:
        Base.metadata.create_all(instance)
        yield instance
    finally:
        instance.dispose()
