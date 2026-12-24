import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("announcements", sa.Column("latest_revision_id", sa.Integer(), nullable=True))
    op.create_index("ix_announcements_latest_revision_id", "announcements", ["latest_revision_id"])
    op.execute(
        """
        UPDATE announcements
        SET latest_revision_id = (
            SELECT MAX(id)
            FROM announcement_revisions
            WHERE announcement_revisions.announcement_id = announcements.id
        )
        """
    )


def downgrade():
    op.drop_index("ix_announcements_latest_revision_id", table_name="announcements")
    op.drop_column("announcements", "latest_revision_id")
