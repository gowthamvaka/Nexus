import unittest

from backend.app.telemetry import Telemetry
from ops.capacity import parse_resources, resource_summary


class CapacityTests(unittest.TestCase):
    def test_process_metrics_parse(self):
        parsed = parse_resources(Telemetry().render())
        self.assertGreaterEqual(parsed["cpu_seconds"], 0)
        with self.assertRaises(ValueError):
            parse_resources("unavailable")

    def test_resource_summary(self):
        samples = [
            (10, dict(cpu_seconds=2, resident_bytes=100)),
            (14, dict(cpu_seconds=4, resident_bytes=150)),
        ]
        self.assertEqual(
            resource_summary(samples),
            dict(samples=2, cpu_cores_average=0.5, resident_bytes_peak=150),
        )
        self.assertIsNone(resource_summary([])["cpu_cores_average"])
        samples.append((15, dict(cpu_seconds=1, resident_bytes=110)))
        self.assertIsNone(resource_summary(samples)["cpu_cores_average"])
