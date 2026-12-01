"""Store source-backed proposals separately from published events."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "event_proposal_batches",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "announcement_revision_id", sa.Integer(),
            sa.ForeignKey("announcement_revisions.id"), nullable=False,
        ),
        sa.Column("extractor", sa.String(32), nullable=False),
        sa.Column("model", sa.String(150), nullable=False),
        sa.Column("created_at", sa.String(32), nullable=False),
        sa.Column("candidates", sa.JSON(), nullable=False),
        sa.UniqueConstraint("announcement_revision_id", "extractor", "model"),
    )
    op.create_index(
        "ix_event_proposal_batches_announcement_revision_id", "event_proposal_batches",
        ["announcement_revision_id"],
    )


def downgrade():
    op.drop_index("ix_event_proposal_batches_announcement_revision_id", "event_proposal_batches")
    op.drop_table("event_proposal_batches")
