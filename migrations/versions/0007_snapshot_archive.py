"""Track immutable object-store copies of announcement revisions."""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("announcement_revisions", sa.Column("archive_key", sa.String(120)))
    op.add_column("announcement_revisions", sa.Column("archive_attempts", sa.Integer(), server_default="0", nullable=False))
    op.add_column("announcement_revisions", sa.Column("archive_available_at", sa.String(32)))
    op.add_column("announcement_revisions", sa.Column("archive_error", sa.String(24)))
    where = sa.text("archive_key IS NULL")
    op.create_index(
        "ix_announcement_revisions_archive_pending", "announcement_revisions", ["archive_available_at", "id"],
        sqlite_where=where, postgresql_where=where,
    )


def downgrade():
    op.drop_index("ix_announcement_revisions_archive_pending", table_name="announcement_revisions")
    for column in ("archive_error", "archive_available_at", "archive_attempts", "archive_key"):
        op.drop_column("announcement_revisions", column)
