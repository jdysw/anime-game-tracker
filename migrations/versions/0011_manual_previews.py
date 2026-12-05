"""Add manual_previews table for zero-deploy operator-added official/forecast previews."""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "manual_previews",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("game", sa.String(200), nullable=False),
        sa.Column("version", sa.String(32), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("phase", sa.String(32), nullable=False, server_default=""),
        sa.Column("pool", sa.String(32), nullable=False, server_default=""),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("aliases", sa.JSON(), nullable=False),
        sa.Column("day", sa.String(10), nullable=False),
        sa.Column("official", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("estimate", sa.Text(), nullable=True),
        sa.Column("source", sa.String(200), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(100), nullable=False),
        sa.Column("created_at", sa.String(32), nullable=False),
    )


def downgrade():
    op.drop_table("manual_previews")
