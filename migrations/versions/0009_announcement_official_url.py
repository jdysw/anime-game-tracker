"""Store verified public announcement links separately from archived snapshots."""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("announcements", sa.Column("official_url", sa.Text()))


def downgrade():
    op.drop_column("announcements", "official_url")
