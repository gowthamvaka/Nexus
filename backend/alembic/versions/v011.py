"""Indexes selected from the disposable 50-run query-plan experiment."""

from alembic import op

revision = "011"
down_revision = "010"


def upgrade():
    op.execute("""
      CREATE INDEX reservation_shipment_status ON reservations(shipment_id,status);
      CREATE INDEX reservation_inventory ON reservations(run_id,resource,status) INCLUDE(qty);
      CREATE INDEX event_cause ON events(run_id,cause_seq) WHERE cause_seq IS NOT NULL;
    """)


def downgrade():
    op.execute("""
      DROP INDEX event_cause;
      DROP INDEX reservation_inventory;
      DROP INDEX reservation_shipment_status;
    """)
