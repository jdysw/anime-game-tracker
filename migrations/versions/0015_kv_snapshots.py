import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "kv_snapshots",
        sa.Column("key", sa.String(100), primary_key=True),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.String(32), nullable=False),
    )


def downgrade():
    op.drop_table("kv_snapshots")
