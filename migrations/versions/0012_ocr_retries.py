"""Track per-image OCR progress and bounded retries."""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("announcement_revisions", sa.Column("ocr_attempts", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("announcement_revisions", sa.Column("ocr_retry_at", sa.String(32)))
    op.add_column("announcement_revisions", sa.Column("ocr_images", sa.JSON()))


def downgrade():
    op.drop_column("announcement_revisions", "ocr_images")
    op.drop_column("announcement_revisions", "ocr_retry_at")
    op.drop_column("announcement_revisions", "ocr_attempts")
