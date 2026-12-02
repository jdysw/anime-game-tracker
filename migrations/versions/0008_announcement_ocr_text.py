"""Store local OCR text extracted from official_media announcement revisions."""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("announcement_revisions", sa.Column("ocr_text", sa.Text()))
    op.add_column("announcement_revisions", sa.Column("ocr_status", sa.String(24)))


def downgrade():
    op.drop_column("announcement_revisions", "ocr_status")
    op.drop_column("announcement_revisions", "ocr_text")
