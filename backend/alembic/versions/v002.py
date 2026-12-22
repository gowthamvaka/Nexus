"""Immutable dispatch lines. Preserve original message history on upgrade."""

from alembic import op

revision = "002"
down_revision = "001"


def upgrade():
    op.execute("""
    CREATE TABLE agreement_dispatches (
        agreement_id uuid REFERENCES agreements,
        dispatch_day int CHECK(dispatch_day>0),
        arrive_day int NOT NULL CHECK(arrive_day>dispatch_day),
        quantity int NOT NULL CHECK(quantity>0),
        reconstructed boolean NOT NULL DEFAULT false,
        PRIMARY KEY(agreement_id,dispatch_day)
    );
    -- Historic prices were negotiated without a schedule. Only show the
    -- allocations from that agreement's own version, never subsequent reuse.
    INSERT INTO agreement_dispatches
    SELECT a.id,s.dispatch_day,s.arrive_day,sum(r.qty),true
    FROM agreements a JOIN negotiations n ON n.id=a.negotiation_id
    JOIN reservations r ON r.agreement_id=a.id AND r.run_id=n.run_id
    JOIN bundles b ON b.id=r.bundle_id AND b.version=a.version
    JOIN shipments s ON s.id=r.shipment_id AND s.bundle_id=b.id
    WHERE n.seller=s.carrier AND r.resource=s.carrier||'/'||s.dispatch_day
    GROUP BY a.id,s.dispatch_day,s.arrive_day;
    CREATE TRIGGER immutable_dispatches BEFORE UPDATE OR DELETE ON agreement_dispatches
        FOR EACH ROW EXECUTE FUNCTION immutable_history();
    CREATE INDEX reservation_transport ON reservations(agreement_id,resource)
        WHERE status IN ('HELD','COMMITTED','CONSUMED');
    GRANT SELECT,INSERT ON agreement_dispatches TO nexus_app;
    """)


def downgrade():
    op.execute("DROP INDEX reservation_transport; DROP TABLE agreement_dispatches")
