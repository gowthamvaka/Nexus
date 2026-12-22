"""Version benchmark caches by model and solver dependency."""

from alembic import op

revision = "008"
down_revision = "007"


def upgrade():
    op.execute("""
      CREATE TABLE benchmark_results (
        run_id uuid NOT NULL, version int NOT NULL, input_hash text NOT NULL,
        model_version text NOT NULL, dependency_version text NOT NULL,
        kind text NOT NULL CHECK(kind IN ('relaxed','minimums')),
        result jsonb NOT NULL,
        PRIMARY KEY(run_id,version,input_hash,model_version,dependency_version,kind),
        FOREIGN KEY(run_id,version) REFERENCES metrics
      );
      CREATE TRIGGER immutable_benchmarks BEFORE UPDATE OR DELETE ON benchmark_results
        FOR EACH ROW EXECUTE FUNCTION immutable_history();
      GRANT SELECT,INSERT ON benchmark_results TO nexus_app;
    """)


def downgrade():
    op.execute("DROP TABLE benchmark_results")
