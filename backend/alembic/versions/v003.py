"""Reconcile committed agreements in previously completed runs."""

from alembic import op

revision = "003"
down_revision = "002"


def upgrade():
    op.execute("""
    WITH totals AS (
      SELECT a.id, a.qty,
        CASE WHEN n.buyer LIKE 'R%' THEN coalesce((
          SELECT sum(s.qty) FROM shipments s JOIN bundles b ON b.id=s.bundle_id
          WHERE b.retail_id=a.id AND s.status='DELIVERED'
        ),0) ELSE coalesce((
          SELECT sum(r.qty) FROM reservations r JOIN shipments s ON s.id=r.shipment_id
          WHERE r.agreement_id=a.id AND r.status='CONSUMED' AND s.status='DELIVERED'
        ),0) END AS delivered
      FROM agreements a JOIN negotiations n ON n.id=a.negotiation_id
      JOIN runs run ON run.id=n.run_id
      WHERE a.status='COMMITTED' AND run.status='COMPLETED'
    )
    UPDATE agreements a SET status=CASE
      WHEN t.delivered >= t.qty THEN 'FULFILLED'
      WHEN t.delivered > 0 THEN 'PARTIALLY_FULFILLED'
      ELSE 'CANCELLED' END
    FROM totals t WHERE a.id=t.id;
    """)


def downgrade():
    # Delivery history remains authoritative after downgrading.
    pass
