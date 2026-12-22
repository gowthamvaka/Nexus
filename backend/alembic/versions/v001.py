"""Initial Nexus schema. Runtime role nexus_app is provisioned separately."""

from alembic import op

revision = "001"
down_revision = None


def upgrade():
    op.execute("""
CREATE TABLE scenarios (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), name text UNIQUE NOT NULL, config jsonb NOT NULL
);
CREATE TABLE runs (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), scenario_id uuid NOT NULL REFERENCES scenarios,
 seed bigint NOT NULL, status text NOT NULL DEFAULT 'CREATED', tick int NOT NULL DEFAULT 0,
 version int NOT NULL DEFAULT 1, seq bigint NOT NULL DEFAULT 0, config jsonb NOT NULL
);
CREATE TABLE agents (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), run_id uuid NOT NULL REFERENCES runs,
 code text NOT NULL, role text NOT NULL, UNIQUE(run_id,code)
);
CREATE TABLE agent_private (
 agent_id uuid PRIMARY KEY REFERENCES agents, policy jsonb NOT NULL
);
CREATE TABLE products (sku text PRIMARY KEY);
INSERT INTO products VALUES ('CHIP'),('CASING'),('CONTROLLER');
CREATE TABLE bom_lines (
 parent text REFERENCES products, component text REFERENCES products, qty int NOT NULL CHECK(qty>0),
 PRIMARY KEY(parent,component)
);
INSERT INTO bom_lines VALUES ('CONTROLLER','CHIP',2),('CONTROLLER','CASING',1);
CREATE TABLE orders (
 run_id uuid REFERENCES runs, code text, version int, qty int NOT NULL CHECK(qty>=0),
 floor_qty int NOT NULL, priority int NOT NULL, preferred int NOT NULL, latest int NOT NULL,
 PRIMARY KEY(run_id,version,code), CHECK(floor_qty BETWEEN 0 AND qty AND priority>0 AND latest>=preferred)
);
CREATE TABLE resource_buckets (
 run_id uuid REFERENCES runs, resource text, capacity int NOT NULL,
 held int NOT NULL DEFAULT 0, committed int NOT NULL DEFAULT 0, consumed int NOT NULL DEFAULT 0,
 PRIMARY KEY(run_id,resource), CHECK(held>=0 AND committed>=0 AND consumed>=0 AND held+committed+consumed<=capacity)
);
CREATE TABLE negotiations (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), run_id uuid NOT NULL REFERENCES runs,
 version int NOT NULL, code text NOT NULL, buyer text NOT NULL, seller text NOT NULL,
 status text NOT NULL, UNIQUE(run_id,version,code)
);
CREATE TABLE messages (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), negotiation_id uuid NOT NULL REFERENCES negotiations,
 seq int NOT NULL, sender text NOT NULL, recipient text NOT NULL, type text NOT NULL,
 terms jsonb, tick int NOT NULL, UNIQUE(negotiation_id,seq)
);
CREATE TABLE agent_decisions (
 agent_id uuid REFERENCES agents, message_id uuid REFERENCES messages, utility double precision,
 reason text NOT NULL, PRIMARY KEY(agent_id,message_id)
);
CREATE TABLE agreements (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), negotiation_id uuid UNIQUE NOT NULL REFERENCES negotiations,
 version int NOT NULL, qty int NOT NULL CHECK(qty>0), price bigint NOT NULL CHECK(price>=0),
 day int NOT NULL, status text NOT NULL, supersedes_id uuid REFERENCES agreements
);
CREATE TABLE bundles (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), run_id uuid NOT NULL, version int NOT NULL, code text NOT NULL,
 status text NOT NULL, retail_id uuid REFERENCES agreements, UNIQUE(run_id,version,code), UNIQUE(run_id,id),
 FOREIGN KEY(run_id,version,code) REFERENCES orders(run_id,version,code)
);
CREATE UNIQUE INDEX active_bundle ON bundles(run_id,code) WHERE status='COMMITTED';
CREATE TABLE reservations (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), run_id uuid NOT NULL, bundle_id uuid NOT NULL,
 resource text NOT NULL, agreement_id uuid REFERENCES agreements, qty int NOT NULL CHECK(qty>0),
 status text NOT NULL CHECK(status IN ('HELD','COMMITTED','RELEASED','CONSUMED')), expires_tick int, shipment_id uuid,
 FOREIGN KEY(run_id,bundle_id) REFERENCES bundles(run_id,id),
 FOREIGN KEY(run_id,resource) REFERENCES resource_buckets
);
CREATE INDEX reservation_lookup ON reservations(run_id,status,bundle_id);
CREATE TABLE shipments (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), bundle_id uuid NOT NULL REFERENCES bundles,
 carrier text NOT NULL, supplier text NOT NULL, qty int NOT NULL CHECK(qty>0),
 dispatch_day int NOT NULL, arrive_day int NOT NULL, status text NOT NULL, CHECK(arrive_day>=dispatch_day)
);
CREATE INDEX shipment_lookup ON shipments(bundle_id);
ALTER TABLE reservations ADD FOREIGN KEY(shipment_id) REFERENCES shipments;
CREATE TABLE disruptions (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), run_id uuid NOT NULL REFERENCES runs,
 key text NOT NULL, request jsonb NOT NULL, version int NOT NULL, UNIQUE(run_id,key)
);
CREATE TABLE replanning_runs (
 disruption_id uuid PRIMARY KEY REFERENCES disruptions, outcome jsonb NOT NULL
);
CREATE TABLE events (
 run_id uuid REFERENCES runs, seq bigint, type text NOT NULL, version int NOT NULL, cause_seq bigint,
 payload jsonb NOT NULL, PRIMARY KEY(run_id,seq), FOREIGN KEY(run_id,cause_seq) REFERENCES events,
 CHECK(cause_seq<seq)
);
CREATE TABLE metrics (
 run_id uuid REFERENCES runs, version int, input_hash text NOT NULL, snapshot jsonb NOT NULL,
 result jsonb NOT NULL, PRIMARY KEY(run_id,version)
);
CREATE TABLE baseline_results (
 run_id uuid REFERENCES runs, version int, input_hash text NOT NULL, result jsonb NOT NULL,
 PRIMARY KEY(run_id,version), FOREIGN KEY(run_id,version) REFERENCES metrics
);
CREATE FUNCTION immutable_history() RETURNS trigger LANGUAGE plpgsql AS $$
 BEGIN RAISE EXCEPTION 'immutable history'; END $$;
CREATE TRIGGER immutable_messages BEFORE UPDATE OR DELETE ON messages FOR EACH ROW EXECUTE FUNCTION immutable_history();
CREATE TRIGGER immutable_events BEFORE UPDATE OR DELETE ON events FOR EACH ROW EXECUTE FUNCTION immutable_history();
GRANT USAGE ON SCHEMA public TO nexus_app;
GRANT SELECT ON alembic_version TO nexus_app;
GRANT SELECT ON products,bom_lines TO nexus_app;
GRANT SELECT, INSERT ON scenarios,orders,agents,negotiations,messages,disruptions,replanning_runs,events,metrics,baseline_results,agent_decisions TO nexus_app;
GRANT SELECT, INSERT, UPDATE ON runs,resource_buckets,bundles,reservations,shipments,agreements,agent_private TO nexus_app;
""")
    for table in ("agent_private", "agent_decisions"):
        op.execute(f"""ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
        ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
        CREATE POLICY own_rows ON {table} USING (agent_id::text=current_setting('nexus.agent_id',true))
        WITH CHECK (agent_id::text=current_setting('nexus.agent_id',true))""")


def downgrade():
    op.execute("""DROP TABLE baseline_results,metrics,events,replanning_runs,disruptions,shipments,
    reservations,bundles,agreements,agent_decisions,messages,negotiations,resource_buckets,
    orders,bom_lines,products,agent_private,agents,runs,scenarios;
    DROP FUNCTION immutable_history()""")
