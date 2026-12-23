"""Offline regression tests for drserver.py CDN path confinement and GET-only lookup. -G"""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


SERVER = Path(__file__).resolve().parents[1]
with patch.object(sys, "path", [str(SERVER), *sys.path]):
    import drserver


class CdnConfinementTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.content = root / "server_content"
        self.localdata = root / "LocalData"
        self.patch_dir = self.localdata / "Patch"
        self.host = "g108na.update.easebar.com"
        (self.content / self.host / "pl").mkdir(parents=True)
        (self.patch_dir / "DownloadCenterInfo" / "202612152206").mkdir(parents=True)

        self.secret_content = root / "outside_content.txt"
        self.secret_content.write_bytes(b"SECRET_CONTENT")
        self.secret_patch = self.localdata / "outside_patch.txt"
        self.secret_patch.write_bytes(b"SECRET_PATCH")

        (self.content / self.host / "fixture_patchmd5_android64_emulator.txt").write_bytes(b"203001010000\n")
        (self.content / self.host / "pl" / "Global_override.txt").write_bytes(b"OVERRIDE")
        (self.patch_dir / "override.txt").write_bytes(b"DUMP_SHADOWED")
        (self.patch_dir / "patchlist_android64_emulator.txt").write_bytes(b"DUMP_LIST")
        (
            self.patch_dir / "DownloadCenterInfo" / "202612152206" / "combinepatchlist_INFO.txt"
        ).write_bytes(b"NESTED_CATALOG")

    def _patched(self):
        return patch.multiple(
            drserver,
            CONTENT_DIR=str(self.content),
            DUMP_PATCH_DIR=str(self.patch_dir),
        )

    def test_legitimate_override_and_patch_fallbacks_work(self):
        with self._patched():
            self.assertEqual(
                drserver.route(self.host, "GET", "/fixture_patchmd5_android64_emulator.txt?v=1", {}, b""),
                (200, "application/octet-stream", b"203001010000\n"),
            )
            self.assertEqual(
                drserver.route(self.host, "GET", "/pl/Global_override.txt", {}, b""),
                (200, "application/octet-stream", b"OVERRIDE"),
            )
            self.assertEqual(
                drserver.route(self.host, "GET", "/pl/Global_patchlist_android64_emulator.txt", {}, b""),
                (200, "application/octet-stream", b"DUMP_LIST"),
            )
            self.assertEqual(
                drserver.route(
                    self.host,
                    "GET",
                    "/pl/Global_DownloadCenterInfo/202612152206/combinepatchlist_INFO.txt",
                    {},
                    b"",
                ),
                (200, "application/octet-stream", b"NESTED_CATALOG"),
            )

    def test_traversal_backslash_drive_and_host_escapes_rejected(self):
        secret_c_slash = str(self.secret_content).replace("\\", "/")
        secret_p_slash = str(self.secret_patch).replace("\\", "/")
        attacks = (
            (self.host, "/../outside_content.txt"),
            (self.host, "/pl/Global_../outside_patch.txt"),
            (self.host, r"/pl/Global_..\outside_patch.txt"),
            (self.host, "/pl/Global_.. /outside_patch.txt"),
            (self.host, "/pl/Global_DownloadCenterInfo/../../outside_patch.txt"),
            (self.host, "/pl/Global_/outside_patch.txt"),
            (self.host, "/pl/Global_" + secret_p_slash),
            (self.host, "/" + secret_c_slash),
            (self.host, "/" + str(self.secret_content)[2:]),
            (self.host, "/\x00evil.txt"),
            (self.host, "/"),
            (self.host, "/pl/Global_"),
            ("..", "/outside_content.txt"),
            (".. ", "/outside_content.txt"),
            ("../LocalData", "/outside_patch.txt"),
            ("g108na.update.easebar.com/..", "/outside_content.txt"),
            (r"g108na.update.easebar.com\..", "/outside_content.txt"),
            ("", "/outside_content.txt"),
        )
        with self._patched():
            for host, path in attacks:
                with self.subTest(host=host, path=path):
                    self.assertIsNone(drserver.cdn_file(host, path))
                    self.assertIsNone(drserver.route(host, "GET", path, {}, b""))

    def test_non_get_routes_skip_cdn_filesystem_stats(self):
        with self._patched():
            with patch("os.path.isfile", side_effect=AssertionError("unexpected isfile on non-GET")):
                auth = drserver.route(self.host, "POST", "/login-server/auth", {}, b"{}")
                self.assertIsNotNone(auth)
                self.assertEqual(auth[0], 200)
                srv_time = drserver.route(self.host, "POST", "/sdk/server_time", {}, b"{}")
                self.assertIsNotNone(srv_time)
                self.assertEqual(srv_time[0], 200)
                self.assertIsNone(drserver.route(self.host, "POST", "/viper.txt", {}, b""))


if __name__ == "__main__":
    unittest.main()
