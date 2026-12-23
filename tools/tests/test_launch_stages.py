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

    def test_overlapping_requests_stay_unknown(self):
        other = self.request.replace("viper.txt", "other")
        # Replies have no request ID. The later request cannot claim either.
        for first, count in ((self.request, 2), (other, 1)):
            with self.subTest(directories=count):
                server = [first, "    Host: example.invalid", self.request,
                          "    X-Test: value", "-> 200", "-> 404"]
                info = summarize([], [], server)
                self.assertEqual(info["directory"],
                                 dict(requests=count, http_200=0, http_404=0, other=0, unknown=count))

    def test_clear_pair_after_overlap(self):
        server = [self.request, self.request, "-> 404", "-> 200",
                  self.request, "-> 200", self.request, "-> 404"]
        self.assertEqual(summarize([], [], server)["directory"],
                         dict(requests=4, http_404=1, http_200=1, other=0, unknown=2))

    def test_driver_error_is_exact(self):
        line = "loader open(/Patch/shaderDriver, 0) failed: errno "
        for code in ("2", "2 (missing)", "20", "22", "200"):
            with self.subTest(code=code):
                self.assertEqual(summarize([], [line + code], [])["driver_record_missing"],
                                 code in ("2", "2 (missing)"))

    def test_patch_fields_must_belong_to_the_same_record(self):
        for line in (
            'drpf {"update_target":"patch"} {"update_target":"app","error_code":1028}',
            'drpf {"update_target":"patch","detail":{"error_code":1029}}',
            'drpf {"update_target":"app","error_code":1028,"detail":{"update_target":"patch"}}',
        ):
            with self.subTest(line=line):
                self.assertEqual(summarize([], [line], [])["patch_errors"], [])
        valid = ['drpf {"detail":{},"update_target":"patch","error_code":1029}',
                 "drpf {'error_code':1028, 'update_target':'patch'}"]
        self.assertEqual(summarize([], valid, [])["patch_errors"], [1029, 1028])

    def test_damaged_marker_does_not_hide_a_later_observation(self):
        client = ['drpf } {"error_code":1028, "update_target":"patch"',
                  'drpf {"update_target":"patch", "error_code":1029}']
        self.assertEqual(summarize([], client, [])["patch_errors"], [1029])

    def test_marked_text_identifies_the_first_record(self):
        marker = "[example.invalid:123] GATE connection opened"
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            log = Path(tmp) / "fixture.log"
            for codec in ("utf-8", "utf-8-sig", "utf-16"):
                for ending in ("", "\n", "\r\n"):
                    with self.subTest(codec=codec, ending=ending):
                        log.write_bytes((marker + ending).encode(codec))
                        self.assertEqual(summarize([], [], lines(log))["entry_evidence"],
                                         "connection_opened")

    def test_marked_text_keeps_the_byte_limit(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            log = Path(tmp) / "fixture.log"
            for codec, limit in (("utf-8-sig", MAX_LINE), ("utf-16", MAX_LINE // 2)):
                with self.subTest(codec=codec):
                    data = ("x"*(limit-1)+"\n"+"x"*limit+"\n"+self.request+"\n-> 200")
                    log.write_bytes(data.encode(codec))
                    records = list(lines(log))
                    self.assertEqual([len(records[0]), records[1]], [limit, ""])
                    self.assertEqual(summarize([], [], records)["directory"]["http_200"], 1)

    def test_utf16_limit_counts_surrogate_pairs(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            log = Path(tmp) / "fixture.log"
            data = "\U00010000" * (MAX_LINE // 4) + "\n" + self.request + "\n-> 404"
            log.write_bytes(b"\xfe\xff" + data.encode("utf-16-be"))
            records = list(lines(log))
            self.assertEqual(records[0], "")
            self.assertEqual(summarize([], [], records)["directory"]["http_404"], 1)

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
