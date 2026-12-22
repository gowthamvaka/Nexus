"""Record trustworthy run lifecycle times for retention reviews."""

from alembic import op

revision = "012"
down_revision = "011"


def upgrade():
    op.execute("""
      -- Existing timestamps are unknown. Do not infer them from migration time.
      ALTER TABLE runs ADD COLUMN created_at timestamptz, ADD COLUMN completed_at timestamptz;
      ALTER TABLE runs ALTER COLUMN created_at SET DEFAULT transaction_timestamp();
      CREATE FUNCTION track_run_times() RETURNS trigger LANGUAGE plpgsql AS $$
      BEGIN
        IF TG_OP = 'INSERT' THEN
          NEW.created_at := transaction_timestamp();
          NEW.completed_at := CASE WHEN NEW.status='COMPLETED' THEN transaction_timestamp() END;
        ELSE
          IF NEW.created_at IS DISTINCT FROM OLD.created_at OR
             NEW.completed_at IS DISTINCT FROM OLD.completed_at THEN
            RAISE EXCEPTION 'run lifecycle timestamps are immutable';
          END IF;
          IF NEW.status='COMPLETED' AND OLD.status<>'COMPLETED' THEN
            NEW.completed_at := transaction_timestamp();
          END IF;
        END IF;
        RETURN NEW;
      END $$;
      CREATE TRIGGER run_lifecycle_times BEFORE INSERT OR UPDATE ON runs
        FOR EACH ROW EXECUTE FUNCTION track_run_times();
      CREATE INDEX runs_retention ON runs(completed_at,id)
        WHERE status='COMPLETED' AND completed_at IS NOT NULL;
    """)


def downgrade():
    op.execute("""
      DROP INDEX runs_retention;
      DROP TRIGGER run_lifecycle_times ON runs;
      DROP FUNCTION track_run_times();
      ALTER TABLE runs DROP COLUMN completed_at, DROP COLUMN created_at;
    """)
