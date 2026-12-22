"""Synthetic startup checks. Run with python -I -B tools/tests/test_launch_stages.py. -AA"""
from pathlib import Path
import json
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from launch_stages import MAX_LINE, lines, summarize


class StartupTest(unittest.TestCase):
    request = "01:02:03.004 [example.invalid:443] HTTPS GET /viper.txt?run=private HTTP/1.1"

    def test_patch_retry_and_recovery(self):
        client = [
            'loader drpf {"update_target":"patch","error_code":1029}',
            'loader drpf {"error_code": 1028, "update_target": "patch"}',
            'loader drpf {"error_code": 1028, "update_target": "patch"}',
            'loader open(/Patch/shaderDriver, 0) failed: errno 2',
        ]
        events = ["[01:10] new_package=False", "patchmd5 version equal", "------->start-gameplay"]
        info = summarize(events, client, [])
        self.assertIs(info["new_package"], False)
        self.assertTrue(info["matching_update"] and info["game_start_requested"])
        self.assertTrue(info["driver_record_missing"])
        self.assertEqual(info["patch_errors"], [1029, 1028])
        self.assertEqual(info["directory"]["requests"], 0)
        self.assertEqual(info["entry_evidence"], "no_entry_markers")

    def test_missing_then_empty_directory(self):
        server = [self.request, "01:02:03.004     Host: example.invalid",
                  "01:02:03.004     X-Test: private", "01:02:03.005     -> 404 (missing)",
                  self.request, "01:02:03.009     -> 200 b'{}'"]
        info = summarize([], [], server)
        self.assertEqual(info["directory"], dict(requests=2, http_404=1, http_200=1, other=0, unknown=0))
        self.assertNotIn("private", json.dumps(info))
        self.assertNotIn("example.invalid", json.dumps(info))
        self.assertFalse(info["game_start_requested"])
        self.assertEqual(info["entry_evidence"], "directory_request_only")

    def test_startup_banner_and_response_body_are_not_connections(self):
        server = ["01:02:03.000 gate: ready", self.request,
                  "01:02:03.009     -> 200 b'[private] GATE connection opened'"]
        info = summarize([], [], server)
        self.assertEqual(info["entry_evidence"], "directory_request_only")
        self.assertNotIn("private", json.dumps(info))

    def test_opening_breaks_an_unfinished_directory_pair(self):
        opening = "01:02:03.009 [local.invalid:123] GATE connection opened\n"
        info = summarize([], [], [self.request, opening, "-> 200"])
        self.assertEqual(info["entry_evidence"], "connection_opened")
        self.assertEqual(info["directory"]["unknown"], 1)
        self.assertEqual(info["directory"]["http_200"], 0)
        self.assertNotIn("local.invalid", json.dumps(info))
        self.assertEqual(summarize([], [], [opening])["directory"]["requests"], 0)

    def test_interleaved_or_incomplete_request(self):
        server = [self.request, "[other.invalid:443] HTTPS GET /other HTTP/1.1", "-> 200",
                  self.request, "-> 500", self.request]
        directory = summarize([], [], server)["directory"]
        self.assertEqual(directory, dict(requests=3, http_404=0, http_200=0, other=1, unknown=2))

    def test_unrelated_numbers_and_urls(self):
        info = summarize([], ["asset 1028", 'unrelated "error_code":1029',
                              'drpf {"update_target":"app","error_code":1028}',
                              'drpf {"update_target":"patch","error_code":1029.5}'],
                         [self.request.replace("viper.txt", "viper.txt.old"), "-> 404"])
        self.assertEqual(info["patch_errors"], [])
        self.assertIsNone(info["new_package"])
        self.assertEqual(info["directory"]["requests"], 0)

    def test_oversized_record_interrupts_a_request(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            log = Path(tmp) / "fixture.log"
            log.write_bytes(self.request.encode() + b"\n" + b"x" * (MAX_LINE+1) + b"\n-> 200\n")
            info = summarize([], [], lines(log))
            self.assertEqual(info["directory"]["unknown"], 1)
            self.assertEqual(info["directory"]["http_200"], 0)

    def test_long_and_non_utf8_lines(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            log = Path(tmp) / "fixture.log"
            log.write_bytes(b"x"*(MAX_LINE+3) + b"->start-gameplay\n\xff new_package=True\n")
            info = summarize(lines(log), [], [])
            self.assertTrue(info["new_package"])
            self.assertFalse(info["game_start_requested"])


if __name__ == "__main__":
    unittest.main()
