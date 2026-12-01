"""Distinguish official article text from RSS summaries."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "announcement_revisions",
        sa.Column("content_kind", sa.String(24), nullable=False, server_default="rss_summary"),
    )


def downgrade():
    op.drop_column("announcement_revisions", "content_kind")
