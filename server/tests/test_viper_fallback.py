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
            # Non-routable RFC 5737 TEST-NET-2 IP: raw 127.x.x.x is skipped by shim_net.c.
            custom = b"America 1 1 Custom 6001 publish_gb 198.51.100.1:4502:1:1:11 America"
            (override_dir / "viper.txt").write_bytes(custom)
            with patch.object(drserver, "CONTENT_DIR", tmp):
                res = drserver.route("g108na.update.easebar.com", "GET", "/viper.txt", {}, b"")
                res_upper = drserver.route("G108NA.UPDATE.EASEBAR.COM", "GET", "/viper.txt", {}, b"")
        self.assertEqual(res, (200, "application/octet-stream", custom))
        self.assertEqual(res_upper, (200, "application/octet-stream", custom))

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

    def test_server_content_cannot_shadow_drloader_local(self):
        with tempfile.TemporaryDirectory() as tmp:
            dl_dir = Path(tmp) / "drloader.local"
            dl_dir.mkdir(parents=True)
            (dl_dir / "gate-login-key").write_bytes(b"FAKE_KEY")
            fake_key = type("K", (), {"pem": b"REAL_PEM"})()
            with patch.object(drserver, "CONTENT_DIR", tmp), patch.object(drserver.gate, "LOGIN_KEY", fake_key):
                res = drserver.route("drloader.local", "GET", "/gate-login-key", {}, b"")
                res_upper = drserver.route("DRLOADER.LOCAL", "GET", "/gate-login-key", {}, b"")
        self.assertEqual(res, (200, "application/x-pem-file", b"REAL_PEM"))
        self.assertEqual(res_upper, (200, "application/x-pem-file", b"REAL_PEM"))

    def test_case_insensitive_dump_patch_lookup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            content = root / "server_content"
            dump_patch = root / "dump_patch"
            content.mkdir()
            dump_patch.mkdir()
            (dump_patch / "patchlist.txt").write_bytes(b"DUMP_PATCH_OK")
            with patch.object(drserver, "CONTENT_DIR", str(content)), patch.object(drserver, "DUMP_PATCH_DIR", str(dump_patch)):
                res_patch = drserver.route("G108NA.UPDATE.EASEBAR.COM", "GET", "/pl/Global_patchlist.txt", {}, b"")
        self.assertEqual(res_patch, (200, "application/octet-stream", b"DUMP_PATCH_OK"))


if __name__ == "__main__":
    unittest.main()
