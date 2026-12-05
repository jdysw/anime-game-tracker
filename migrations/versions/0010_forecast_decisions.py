"""Add forecast_decisions table for operator review of community forecast candidates."""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "forecast_decisions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("candidate_key", sa.String(160), nullable=False),
        sa.Column("source_key", sa.String(100), nullable=False),
        sa.Column("game", sa.String(200), nullable=False),
        sa.Column("version", sa.String(32), nullable=False),
        sa.Column("phase", sa.String(32), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("raw_slug", sa.String(120), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("aliases", sa.JSON(), nullable=True),
        sa.Column("reviewer", sa.String(100), nullable=False),
        sa.Column("reviewed_at", sa.String(32), nullable=False),
        sa.UniqueConstraint("candidate_key", name="uq_forecast_decisions_candidate_key"),
    )
    op.create_index("ix_forecast_decisions_candidate_key", "forecast_decisions", ["candidate_key"], unique=True)


def downgrade():
    op.drop_index("ix_forecast_decisions_candidate_key", table_name="forecast_decisions")
    op.drop_table("forecast_decisions")
