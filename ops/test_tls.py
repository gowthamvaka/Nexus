import unittest

from ops.check_tls import origin_url


class TlsProbeTests(unittest.TestCase):
    def test_origin_requires_verified_https(self):
        self.assertEqual(
            origin_url("https://localhost:55443/"), "https://localhost:55443"
        )
        for value in (
            "http://localhost",
            "https://user@localhost",
            "https://localhost/path",
            "https://localhost/?token=secret",
        ):
            with self.assertRaises(ValueError):
                origin_url(value)
