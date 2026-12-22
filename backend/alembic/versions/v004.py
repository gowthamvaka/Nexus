"""Store immutable plan projections and constrained benchmark results."""

from alembic import op

revision = "004"
down_revision = "003"


def upgrade():
    op.execute("""
    CREATE TABLE plan_projections (
      run_id uuid, version int, projection jsonb NOT NULL,
      reconstructed boolean NOT NULL DEFAULT false,
      PRIMARY KEY(run_id,version), FOREIGN KEY(run_id,version) REFERENCES metrics
    );
    CREATE TABLE constrained_baseline_results (
      run_id uuid, version int, input_hash text NOT NULL, result jsonb NOT NULL,
      PRIMARY KEY(run_id,version), FOREIGN KEY(run_id,version) REFERENCES metrics
    );
    CREATE FUNCTION build_plan_projection(rid uuid, ver int) RETURNS jsonb
    LANGUAGE sql STABLE AS $$
      WITH snap AS (
        SELECT snapshot, (snapshot->'inputs'->>'tick')::int AS tick
        FROM metrics WHERE run_id=rid AND version=ver
      ), lots AS (
        SELECT s.*, b.code, b.retail_id FROM shipments s
        JOIN bundles b ON b.id=s.bundle_id CROSS JOIN snap
        WHERE b.run_id=rid AND (
          b.version=ver OR coalesce(snap.snapshot->'carried','[]'::jsonb) ? b.id::text
          OR (b.version<ver AND s.status IN ('DISPATCHED','DELIVERED') AND s.dispatch_day<=snap.tick)
        )
      ), legs AS (
        SELECT r.id,r.bundle_id,r.shipment_id,r.resource,r.qty,r.agreement_id,
          l.code,l.carrier,l.dispatch_day,l.arrive_day,
          CASE WHEN l.dispatch_day<=snap.tick THEN 'CONSUMED' ELSE 'COMMITTED' END AS status
        FROM reservations r JOIN lots l ON l.id=r.shipment_id CROSS JOIN snap
        WHERE r.run_id=rid
      ), deals AS (
        SELECT a.id,a.qty,a.price,a.day,'COMMITTED'::text AS status
        FROM agreements a WHERE a.id IN (
          SELECT agreement_id FROM legs WHERE agreement_id IS NOT NULL
          UNION SELECT retail_id FROM lots WHERE retail_id IS NOT NULL
        )
      )
      SELECT jsonb_build_object(
        'shipments',snap.snapshot->'allocations',
        'lots',coalesce((SELECT jsonb_agg(jsonb_build_object(
          'id',l.id,'qty',l.qty,'retail_id',l.retail_id) ORDER BY l.id) FROM lots l),'[]'::jsonb),
        'reservations',coalesce((SELECT jsonb_agg(to_jsonb(legs) ORDER BY id) FROM legs),'[]'::jsonb),
        'agreements',coalesce((SELECT jsonb_agg(to_jsonb(deals) ORDER BY id) FROM deals),'[]'::jsonb)
      ) FROM snap
    $$;
    INSERT INTO plan_projections
      SELECT run_id,version,build_plan_projection(run_id,version),true FROM metrics;
    CREATE TRIGGER immutable_plans BEFORE UPDATE OR DELETE ON plan_projections
      FOR EACH ROW EXECUTE FUNCTION immutable_history();
    CREATE TRIGGER immutable_constrained_baselines BEFORE UPDATE OR DELETE ON constrained_baseline_results
      FOR EACH ROW EXECUTE FUNCTION immutable_history();
    GRANT SELECT,INSERT ON plan_projections,constrained_baseline_results TO nexus_app;
    GRANT UPDATE(status) ON negotiations TO nexus_app;
    """)


def downgrade():
    op.execute("""
      REVOKE UPDATE(status) ON negotiations FROM nexus_app;
      DROP TABLE constrained_baseline_results;
      DROP TABLE plan_projections;
      DROP FUNCTION build_plan_projection(uuid,int);
    """)
