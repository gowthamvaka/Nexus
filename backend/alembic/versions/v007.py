"""Individual operator credentials and authorization audit."""

from alembic import op

revision = "007"
down_revision = "006"


def upgrade():
    op.execute("""
      CREATE TABLE operators (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), name text UNIQUE NOT NULL,
        role text NOT NULL CHECK(role IN
          ('administrator','operator','manager','analyst','auditor','viewer')),
        token_hash text UNIQUE NOT NULL, active boolean NOT NULL DEFAULT true,
        created_at timestamptz NOT NULL DEFAULT now()
      );
      CREATE TABLE access_audit (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        actor text NOT NULL, action text NOT NULL, subject text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now()
      );
      CREATE TRIGGER immutable_access_audit BEFORE UPDATE OR DELETE ON access_audit
        FOR EACH ROW EXECUTE FUNCTION immutable_history();
      GRANT SELECT,INSERT,UPDATE ON operators TO nexus_app;
      GRANT SELECT,INSERT ON access_audit TO nexus_app;
      GRANT USAGE ON SEQUENCE access_audit_id_seq TO nexus_app;
    """)


def downgrade():
    op.execute("DROP TABLE access_audit; DROP TABLE operators")
