"""Persist source collection attempts for scheduling and alerts."""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "collection_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("task_id", sa.String(64), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("source_key", sa.String(100), nullable=False),
        sa.Column("trigger", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("started_at", sa.String(32), nullable=False),
        sa.Column("finished_at", sa.String(32)),
        sa.Column("error_code", sa.String(32)),
        sa.Column("counts", sa.JSON()),
        sa.UniqueConstraint("task_id", "attempt"),
    )
    op.create_index("ix_collection_runs_source_id", "collection_runs", ["source_key", "id"])
    where = sa.text("status = 'running'")
    op.create_index(
        "uq_collection_runs_active_source", "collection_runs", ["source_key"],
        unique=True, sqlite_where=where, postgresql_where=where,
    )


def downgrade():
    op.drop_table("collection_runs")
