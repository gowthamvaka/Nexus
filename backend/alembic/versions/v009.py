"""Store public decision reason codes without exposing private policy values."""

from alembic import op

revision = "009"
down_revision = "008"


def upgrade():
    op.execute("""
      CREATE TABLE decision_explanations (
        message_id uuid PRIMARY KEY REFERENCES messages, reason_code text NOT NULL
      );
      CREATE TRIGGER immutable_explanations BEFORE UPDATE OR DELETE ON decision_explanations
        FOR EACH ROW EXECUTE FUNCTION immutable_history();
      GRANT SELECT,INSERT ON decision_explanations TO nexus_app;
    """)


def downgrade():
    op.execute("DROP TABLE decision_explanations")
