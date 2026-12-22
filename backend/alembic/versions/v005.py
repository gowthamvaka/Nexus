"""Durable command receipts."""

from alembic import op

revision = "005"
down_revision = "004"


def upgrade():
    op.execute("""
      CREATE TABLE command_receipts (
        scope text NOT NULL, key text NOT NULL, fingerprint text NOT NULL,
        response jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY(scope,key)
      );
      CREATE TRIGGER immutable_receipts BEFORE UPDATE OR DELETE ON command_receipts
        FOR EACH ROW EXECUTE FUNCTION immutable_history();
      GRANT SELECT,INSERT ON command_receipts TO nexus_app;
    """)


def downgrade():
    op.execute("DROP TABLE command_receipts")
