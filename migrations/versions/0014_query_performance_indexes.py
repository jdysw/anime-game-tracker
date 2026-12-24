from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index(
        "ix_announcement_revisions_announcement_id_id",
        "announcement_revisions",
        ["announcement_id", "id"],
    )
    op.create_index(
        "ix_events_active_kind_starts_on",
        "events",
        ["active", "kind", "starts_on"],
    )
    op.create_index("ix_events_ends_on", "events", ["ends_on"])
    op.create_index("ix_events_evidence_id", "events", ["evidence_id"])


def downgrade():
    op.drop_index("ix_events_evidence_id", table_name="events")
    op.drop_index("ix_events_ends_on", table_name="events")
    op.drop_index("ix_events_active_kind_starts_on", table_name="events")
    op.drop_index("ix_announcement_revisions_announcement_id_id", table_name="announcement_revisions")
