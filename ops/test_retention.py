"""Tests for fail-closed retention policy validation."""

from datetime import datetime, timedelta, timezone
import unittest

from ops.retention import review_settings


class RetentionTests(unittest.TestCase):
    def test_approval_and_holds_required(self):
        now = datetime.now(timezone.utc)
        policy = {
            "approved_by": "owner",
            "approved_at": now.isoformat(),
            "completed_run_retention_days": 30,
            "max_hold_review_hours": 24,
        }
        holds = {
            "reviewed_by": "reviewer",
            "reviewed_at": now.isoformat(),
            "run_ids": ["00000000-0000-0000-0000-000000000001"],
        }
        cutoff, ids = review_settings(policy, holds, now)
        self.assertEqual(cutoff, now - timedelta(days=30))
        self.assertEqual(len(ids), 1)
        for invalid in (
            {**policy, "approved_by": None},
            {**policy, "completed_run_retention_days": None},
            {**policy, "approved_at": (now + timedelta(days=1)).isoformat()},
        ):
            with self.assertRaises((ValueError, KeyError, TypeError)):
                review_settings(invalid, holds, now)
        with self.assertRaises(ValueError):
            review_settings(policy, {**holds, "run_ids": ["invalid"]}, now)
        with self.assertRaises(ValueError):
            review_settings(
                policy,
                {**holds, "reviewed_at": (now - timedelta(days=2)).isoformat()},
                now,
            )


if __name__ == "__main__":
    unittest.main()
