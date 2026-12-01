"""Persist candidate decisions and evidence carried into the calendar."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    for table in ("events", "event_revisions"):
        op.add_column(table, sa.Column("starts_at", sa.String(5)))
        op.add_column(table, sa.Column("ends_at", sa.String(5)))
        op.add_column(table, sa.Column("evidence_excerpt", sa.Text()))
    op.create_table(
        "event_proposal_reviews",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("batch_id", sa.Integer(), sa.ForeignKey("event_proposal_batches.id"), nullable=False),
        sa.Column("candidate_index", sa.Integer(), nullable=False),
        sa.Column("announcement_revision_id", sa.Integer(),
                  sa.ForeignKey("announcement_revisions.id"), nullable=False),
        sa.Column("event_id", sa.Integer(), sa.ForeignKey("events.id")),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("reviewer", sa.String(100), nullable=False),
        sa.Column("reviewed_at", sa.String(32), nullable=False),
        sa.Column("request", sa.JSON(), nullable=False),
        sa.UniqueConstraint("batch_id", "candidate_index"),
        sa.UniqueConstraint("event_id", "announcement_revision_id"),
    )


def downgrade():
    op.drop_table("event_proposal_reviews")
    for table in ("event_revisions", "events"):
        for column in ("evidence_excerpt", "ends_at", "starts_at"):
            op.drop_column(table, column)
