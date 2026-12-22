"""Tests for deployment failure handling without a Docker daemon."""

import subprocess
import unittest
from unittest.mock import patch
import json

from ops.deploy import Deployment

OLD = "sha256:" + "1" * 64
NEW = "ghcr.io/example/nexus@sha256:" + "2" * 64


class SimulatedDeployment(Deployment):
    def __init__(self, failure=None, compatible=True):
        super().__init__(["docker", "compose"], {})
        self.calls = []
        self.failure = failure
        self.old_compatible = compatible

    def command(self, args, image, capture=False):
        self.calls.append((args, image))
        if args[1:3] == ["image", "pull"] and self.failure == "pull":
            raise subprocess.CalledProcessError(1, args)
        return ""

    def previous_image(self, target):
        return OLD

    def dc(self, args, image, capture=False):
        self.calls.append((args, image))
        if (
            "migrate" in args and "python" not in args and self.failure == "migration"
        ) or (
            args[0] == "up"
            and "api" in args
            and image == NEW
            and self.failure == "startup"
        ):
            raise subprocess.CalledProcessError(1, args)
        if "migrate" in args and "python" in args:
            return json.dumps(
                {
                    "current": "012",
                    "target": "013" if self.failure == "schema" else "012",
                }
            )
        if "-c" in args and args[0] == "run" and not self.old_compatible:
            raise subprocess.CalledProcessError(1, args)
        return ""


class DeploymentTests(unittest.TestCase):
    def test_edge_is_pulled_before_api_stop_and_started_after_readiness(self):
        deploy = SimulatedDeployment()
        deploy.edge = True
        with (
            patch.object(deploy, "edge_config", return_value="nexus.example.com"),
            patch.object(deploy, "edge_smoke") as smoke_check,
        ):
            deploy.deploy(NEW)
            smoke_check.assert_called_once_with("nexus.example.com")
        pull = next(i for i, (a, _) in enumerate(deploy.calls) if a == ["pull", "edge"])
        stop = next(i for i, (a, _) in enumerate(deploy.calls) if a == ["stop", "api"])
        smoke = next(i for i, (a, _) in enumerate(deploy.calls) if a[0] == "exec")
        edge = next(
            i for i, (a, _) in enumerate(deploy.calls) if a[0] == "up" and "edge" in a
        )
        self.assertLess(pull, stop)
        self.assertLess(smoke, edge)

    def test_edge_rejects_unpinned_image(self):
        deploy = SimulatedDeployment()
        config = {
            "services": {
                "edge": {
                    "image": "caddy:latest",
                    "environment": {"NEXUS_DOMAIN": "nexus.example.com"},
                }
            }
        }
        with patch.object(deploy, "dc", return_value=json.dumps(config)):
            with self.assertRaisesRegex(ValueError, "pinned"):
                deploy.edge_config(NEW)

    def test_success(self):
        deploy = SimulatedDeployment()
        deploy.deploy(NEW)
        self.assertTrue(any("migrate" in args for args, _ in deploy.calls))
        self.assertTrue(any(args[0] == "exec" for args, _ in deploy.calls))

    def test_schema_change_requires_review_before_stopping_api(self):
        deploy = SimulatedDeployment("schema")
        with self.assertRaisesRegex(RuntimeError, "running API was left untouched"):
            deploy.deploy(NEW)
        self.assertFalse(any(args[0] == "stop" for args, _ in deploy.calls))
        deploy.deploy(NEW, allow_schema_change=True)
        self.assertTrue(any(args[0] == "stop" for args, _ in deploy.calls))

    def test_rolls_back_only_after_compatibility_check(self):
        for failure in ("migration", "startup"):
            with self.subTest(failure=failure):
                deploy = SimulatedDeployment(failure)
                with self.assertRaisesRegex(RuntimeError, "previous image restored"):
                    deploy.deploy(NEW)
                probe = next(
                    i
                    for i, (a, image) in enumerate(deploy.calls)
                    if a[0] == "run" and image == OLD
                )
                restart = next(
                    i
                    for i, (a, image) in enumerate(deploy.calls)
                    if a[0] == "up" and "api" in a and image == OLD
                )
                self.assertLess(probe, restart)

    def test_incompatible_schema_leaves_api_stopped(self):
        deploy = SimulatedDeployment("startup", compatible=False)
        with self.assertRaisesRegex(RuntimeError, "API remains stopped"):
            deploy.deploy(NEW)
        self.assertFalse(
            any(
                a[0] == "up" and "api" in a and image == OLD
                for a, image in deploy.calls
            )
        )

    def test_rejects_mutable_images_and_failed_pull_before_stopping(self):
        deploy = SimulatedDeployment("pull")
        with self.assertRaises(ValueError):
            deploy.deploy("ghcr.io/example/nexus:latest")
        with self.assertRaises(subprocess.CalledProcessError):
            deploy.deploy(NEW)
        self.assertFalse(any(a[0] == "stop" for a, _ in deploy.calls))


if __name__ == "__main__":
    unittest.main()
