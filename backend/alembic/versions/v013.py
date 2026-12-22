"""Bind command receipts to the authenticated principal."""

from alembic import op

revision = "013"
down_revision = "012"


def upgrade():
    # Older immutable receipts have no trustworthy owner. Leave them unassigned.
    op.execute("ALTER TABLE command_receipts ADD COLUMN owner_id text")


def downgrade():
    op.execute("ALTER TABLE command_receipts DROP COLUMN owner_id")
