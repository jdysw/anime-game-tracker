"""Attach corroborating announcements to precisely one event revision."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("event_proposal_reviews") as batch:
        batch.add_column(sa.Column("linked_event_revision_id", sa.Integer()))
        batch.add_column(sa.Column("linked_evidence_excerpt", sa.Text()))
        batch.create_foreign_key(
            "fk_event_proposal_reviews_linked_revision", "event_revisions",
            ["linked_event_revision_id"], ["id"],
        )
        batch.create_index("ix_event_proposal_reviews_linked_event_revision_id", ["linked_event_revision_id"])


def downgrade():
    with op.batch_alter_table("event_proposal_reviews") as batch:
        batch.drop_index("ix_event_proposal_reviews_linked_event_revision_id")
        batch.drop_constraint("fk_event_proposal_reviews_linked_revision", type_="foreignkey")
        batch.drop_column("linked_evidence_excerpt")
        batch.drop_column("linked_event_revision_id")
