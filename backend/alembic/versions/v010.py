"""Share request quotas across API instances."""

from alembic import op

revision = "010"
down_revision = "009"


def upgrade():
    op.execute("""
      CREATE TABLE request_budgets (
        identity_hash text NOT NULL,
        category text NOT NULL CHECK (category IN ('read','write','stream')),
        window_start timestamptz NOT NULL,
        hits integer NOT NULL CHECK (hits > 0),
        PRIMARY KEY(identity_hash,category)
      );
      GRANT SELECT,INSERT,UPDATE ON request_budgets TO nexus_app;
    """)


def downgrade():
    op.execute("DROP TABLE request_budgets")
