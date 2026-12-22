"""Produce a read-only retention review from an approved policy and hold register."""

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from uuid import UUID


def timestamp(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Timestamps must include a time zone")
    return parsed


def review_settings(policy, holds, now):
    if not policy.get("approved_by") or not holds.get("reviewed_by"):
        raise ValueError("Policy approval and hold review are required")
    if timestamp(policy["approved_at"]) > now or timestamp(holds["reviewed_at"]) > now:
        raise ValueError("Approval and hold review cannot be in the future")
    days = policy["completed_run_retention_days"]
    if type(days) is not int or days < 1:
        raise ValueError("Retention days must be a positive integer")
    max_hold_age = policy["max_hold_review_hours"]
    if type(max_hold_age) is not int or max_hold_age < 1:
        raise ValueError("Maximum hold review age must be a positive integer")
    if now - timestamp(holds["reviewed_at"]) > timedelta(hours=max_hold_age):
        raise ValueError("Legal hold register must be reviewed again")
    if not isinstance(holds["run_ids"], list):
        raise ValueError("A reviewed list of held run IDs is required")
    return now - timedelta(days=days), {str(UUID(i)) for i in holds["run_ids"]}


def review(engine, policy, holds, now=None):
    from sqlalchemy import text

    now = now or datetime.now(timezone.utc)
    cutoff, held = review_settings(policy, holds, now)
    candidates, held_count = [], 0
    with engine.connect() as conn:
        conn.exec_driver_sql(
            "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
        )
        unknown = conn.scalar(
            text(
                "select count(*) from runs where status='COMPLETED' and completed_at is null"
            )
        )
        rows = conn.execution_options(stream_results=True).execute(
            text(
                "select id,completed_at from runs where status='COMPLETED' "
                "and completed_at < :cutoff order by completed_at,id"
            ),
            {"cutoff": cutoff},
        )
        for run_id, completed_at in rows:
            if str(run_id) in held:
                held_count += 1
            else:
                candidates.append(
                    {"run_id": str(run_id), "completed_at": completed_at.isoformat()}
                )
    return {
        "reviewed_at": now.isoformat(),
        "cutoff": cutoff.isoformat(),
        "unknown_completion_time_excluded": unknown,
        "held_excluded": held_count,
        "candidates_for_archive_review": candidates,
        "deletion_authorized": False,
    }


def main():
    from sqlalchemy import create_engine

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy", type=Path, required=True)
    parser.add_argument("--holds", type=Path, required=True)
    args = parser.parse_args()
    if not os.environ.get("NEXUS_RETENTION_URL"):
        parser.error("Set NEXUS_RETENTION_URL to a read-only PostgreSQL connection URL")
    policy = json.loads(args.policy.read_text(encoding="utf-8"))
    holds = json.loads(args.holds.read_text(encoding="utf-8"))
    engine = create_engine(os.environ["NEXUS_RETENTION_URL"], hide_parameters=True)
    try:
        print(json.dumps(review(engine, policy, holds), indent=2))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
