from alembic import context

from apps.api import models
from apps.api.db import make_engine

engine = make_engine()
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=models.Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
engine.dispose()
