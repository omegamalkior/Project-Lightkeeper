"""Offline regression tests for drserver.py loopback viper.txt fallback. -G"""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


SERVER = Path(__file__).resolve().parents[1]
with patch.object(sys, "path", [str(SERVER), *sys.path]):
    import drserver


class ViperFallbackTests(unittest.TestCase):
    def test_loopback_fallback_when_override_absent(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(drserver, "CONTENT_DIR", tmp):
                res = drserver.route("g108na.update.easebar.com", "GET", "/viper.txt?v=1", {}, b"")
        self.assertIsNotNone(res)
        status, ctype, body = res
        self.assertEqual(status, 200)
        self.assertEqual(ctype, "text/plain; charset=utf-8")
        self.assertNotIn(b"\r", body)
        self.assertFalse(body.endswith(b"\n"))
        fields = body.decode("ascii").split(" ")
        self.assertEqual(len(fields), 8)
        self.assertEqual(fields, ["America", "1", "1", "NA", "6001", "publish_gb", "192.0.2.1:4502:1:1:11", "America"])

    def test_runtime_override_wins_over_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            override_dir = Path(tmp) / "g108na.update.easebar.com"
            override_dir.mkdir(parents=True)
            custom = b"America 1 1 Custom 6001 publish_gb 127.0.0.1:4502:1:1:11 America"
            (override_dir / "viper.txt").write_bytes(custom)
            with patch.object(drserver, "CONTENT_DIR", tmp):
                res = drserver.route("g108na.update.easebar.com", "GET", "/viper.txt", {}, b"")
        self.assertEqual(res, (200, "application/octet-stream", custom))

    def test_non_matching_host_or_method_not_intercepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(drserver, "CONTENT_DIR", tmp):
                self.assertIsNone(drserver.route("example.com", "GET", "/viper.txt", {}, b""))
                self.assertIsNone(drserver.route("g108na.update.easebar.com", "POST", "/viper.txt", {}, b""))

    def test_case_insensitive_and_fqdn_host_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(drserver, "CONTENT_DIR", tmp):
                for host in ("G108NA.UPDATE.EASEBAR.COM", "g108eu.update.easebar.com."):
                    with self.subTest(host=host):
                        res = drserver.route(host, "GET", "/viper.txt?v=1", {}, b"")
                        self.assertIsNotNone(res)
                        self.assertEqual(res[0], 200)
                        self.assertEqual(res[2], b"America 1 1 NA 6001 publish_gb 192.0.2.1:4502:1:1:11 America")

    def test_malformed_or_bare_easebar_host_not_intercepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(drserver, "CONTENT_DIR", tmp):
                for bad in ("", ".update.easebar.com", "..update.easebar.com",
                            "a..update.easebar.com", "g108na.update.easebar.com..", "update.easebar.com"):
                    with self.subTest(host=bad):
                        self.assertIsNone(drserver.route(bad, "GET", "/viper.txt", {}, b""))

    def test_fallback_gate_ip_recognized_as_gate(self):
        self.assertTrue(drserver.is_gate("192.0.2.1", 4502))


if __name__ == "__main__":
    unittest.main()
