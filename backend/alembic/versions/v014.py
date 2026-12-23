"""Immutable public provenance for actual negotiation decisions."""

from alembic import op

revision = "014"
down_revision = "013"


def upgrade():
    op.execute("""
      CREATE TABLE decision_evidence (
        message_id uuid PRIMARY KEY REFERENCES messages,
        source text NOT NULL CHECK (source IN ('GEMINI','MOCK','POLICY')),
        provider text NOT NULL,
        model text NOT NULL,
        prompt_version text NOT NULL,
        round integer NOT NULL CHECK (round > 0),
        explanation text NOT NULL,
        validation text NOT NULL CHECK (validation = 'VALID'),
        fallback boolean NOT NULL DEFAULT false,
        attempts integer NOT NULL CHECK (attempts > 0),
        context jsonb NOT NULL,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp()
      );
      CREATE TRIGGER immutable_decision_evidence BEFORE UPDATE OR DELETE ON decision_evidence
        FOR EACH ROW EXECUTE FUNCTION immutable_history();
      GRANT SELECT, INSERT ON decision_evidence TO nexus_app;
    """)


def downgrade():
    op.execute("DROP TABLE decision_evidence")
