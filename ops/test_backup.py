"""Tests for backup publication and freshness checks."""

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch

from ops.backup_health import inspect, write_metrics
from ops.database import backup, pipe


class BackupTests(unittest.TestCase):
    def test_stream_checks_both_processes(self):
        source = [sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'dump')"]
        sink = [
            sys.executable,
            "-c",
            "import sys; assert sys.stdin.buffer.read() == b'dump'",
        ]
        pipe(source, sink)
        with self.assertRaisesRegex(RuntimeError, "stream failed"):
            pipe([sys.executable, "-c", "raise SystemExit(1)"], sink)
        with self.assertRaisesRegex(RuntimeError, "stream failed"):
            pipe(source, [sys.executable, "-c", "raise SystemExit(1)"])

    def test_metrics_publish_healthy_and_unhealthy(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "backup.prom"
            write_metrics(output, {"healthy": False})
            self.assertIn("nexus_backup_healthy 0", output.read_text())
            write_metrics(output, {"healthy": True})
            self.assertIn("nexus_backup_healthy 1", output.read_text())
            self.assertEqual(len(list(Path(temp).iterdir())), 1)
        with self.assertRaises(ValueError):
            inspect(".", float("nan"))

    def test_freshness_and_invalid_archives(self):
        now = datetime.now(timezone.utc)
        with tempfile.TemporaryDirectory() as temp:
            self.assertFalse(inspect(temp, 24, now)["healthy"])
            path = Path(temp) / "nexus-test.dump.age"
            path.write_bytes(b"age-encryption.org/v1\n-> example")
            os.utime(path, (now.timestamp(), now.timestamp()))
            self.assertTrue(inspect(temp, 24, now)["healthy"])
            old = (now - timedelta(hours=25)).timestamp()
            os.utime(path, (old, old))
            self.assertFalse(inspect(temp, 24, now)["healthy"])
            path.write_bytes(b"invalid")
            self.assertFalse(inspect(temp, 24, now)["header_valid"])

    def test_failed_encryption_does_not_publish(self):
        with tempfile.TemporaryDirectory() as temp:

            def fail(source, destination):
                Path(destination[-1]).write_bytes(b"partial")
                raise RuntimeError("encryption failed")

            with (
                patch(
                    "ops.database.age_command", side_effect=lambda *args: ["age", *args]
                ),
                patch("ops.database.pipe", side_effect=fail),
            ):
                with self.assertRaisesRegex(RuntimeError, "encryption failed"):
                    backup(temp, "age1recipient")
            self.assertEqual(list(Path(temp).iterdir()), [])

    def test_success_publishes_only_complete_archive(self):
        with tempfile.TemporaryDirectory() as temp:

            def encrypt(source, destination):
                Path(destination[-1]).write_bytes(b"age-encryption.org/v1\ncomplete")

            with (
                patch(
                    "ops.database.age_command", side_effect=lambda *args: ["age", *args]
                ),
                patch("ops.database.pipe", side_effect=encrypt),
            ):
                backup(temp, "age1recipient")
            self.assertTrue(inspect(temp, 24)["healthy"])
            self.assertEqual(len(list(Path(temp).iterdir())), 1)


if __name__ == "__main__":
    unittest.main()
