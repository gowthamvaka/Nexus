"""Enforce shipment ownership and lifecycle values."""

from alembic import op

revision = "006"
down_revision = "005"


def upgrade():
    op.execute("""
      ALTER TABLE shipments ADD CONSTRAINT shipment_state
        CHECK (status IN ('PLANNED','DISPATCHED','DELIVERED','CANCELLED'));
      ALTER TABLE shipments ADD CONSTRAINT shipment_bundle_identity UNIQUE(id,bundle_id);
      ALTER TABLE reservations ADD CONSTRAINT reservation_shipment_bundle
        FOREIGN KEY(shipment_id,bundle_id) REFERENCES shipments(id,bundle_id);
      ALTER TABLE agreements ADD CONSTRAINT agreement_state CHECK (status IN
        ('VALIDATED','COMMITTED','FULFILLED','PARTIALLY_FULFILLED','CANCELLED','SUPERSEDED','EXPIRED'));
      ALTER TABLE bundles ADD CONSTRAINT bundle_state
        CHECK (status IN ('BUILDING','COMMITTED','SUPERSEDED','FAILED'));
      ALTER TABLE runs ADD CONSTRAINT run_state
        CHECK (status IN ('CREATED','STABLE','PAUSED','REPLANNING','COMPLETED'));
      ALTER TABLE runs ADD CONSTRAINT run_clock CHECK (tick BETWEEN 0 AND 6 AND version>0);
    """)


def downgrade():
    op.execute("""
      ALTER TABLE runs DROP CONSTRAINT run_clock, DROP CONSTRAINT run_state;
      ALTER TABLE bundles DROP CONSTRAINT bundle_state;
      ALTER TABLE agreements DROP CONSTRAINT agreement_state;
      ALTER TABLE reservations DROP CONSTRAINT reservation_shipment_bundle;
      ALTER TABLE shipments DROP CONSTRAINT shipment_bundle_identity, DROP CONSTRAINT shipment_state;
    """)
