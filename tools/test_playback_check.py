"""Synthetic, offline regression tests for playback_check."""

import json
import unittest

from playback_check import summarize


INTRO = b"Video/Login/login_part1_in.mp4"
LOOP = b"Video/Login/login_part1_loop.mp4"
METHOD = b"com/netease/messiah/CCLive.StartLiveWithLocalVideo"
WARNING = b"  1.250 W 7 jni  unimplemented " + METHOD + b'("'
PROBE = b"  1.000 D 7 loader  "


class PlaybackCheckTests(unittest.TestCase):
    def test_summary_and_lookup_do_not_duplicate_warning(self):
        result = summarize([
            b"0.200 I 7 jni GetMethodID " + METHOD + b"() [no implementation]",
            WARNING + INTRO + b'", 0) -> default',
            b"1.350 I 7 loader  1 x " + METHOD + b"() [unimplemented]",
        ])
        self.assertEqual(result["intro"]["unhandled_start"], 1)
        self.assertEqual(result["unclassified_unhandled_start"], 0)

    def test_failed_probe_is_not_a_start(self):
        result = summarize([PROBE + b"stat(/example/" + LOOP + b") failed"])
        self.assertEqual(result["loop"], {
            "stat_failed": 1, "open_enoent": 0, "unhandled_start": 0,
        })

    def test_open_failure_distinguishes_cause_and_ignores_stdio_echo(self):
        result = summarize([
            PROBE + b"open(/demo/" + INTRO + b", 0) failed: errno 2",
            PROBE + b"fopen(/demo/" + INTRO + b", r) -> fd -1",
            PROBE + b"open(/demo/" + INTRO + b", 0) failed: errno 20",
            PROBE + b"open(/demo/" + LOOP + b", 0) failed: errno 13",
        ])
        self.assertEqual(result["intro"]["open_enoent"], 1)
        self.assertEqual(result["loop"]["open_enoent"], 0)

    def test_first_argument_only_and_no_input_values_in_output(self):
        result = summarize([
            WARNING + b'unknown", "' + INTRO + b'")',
            WARNING + b'other/' + LOOP + b'.old", 0)',
            WARNING + b'broken\xff',
            WARNING + LOOP.replace(b"/", b"\\") + b'", 0)',
        ])
        self.assertEqual(result["intro"]["unhandled_start"], 0)
        self.assertEqual(result["loop"]["unhandled_start"], 1)
        self.assertEqual(result["unclassified_unhandled_start"], 3)
        self.assertNotIn("broken", json.dumps(result))

    def test_no_success_from_renderer_or_completion_markers(self):
        for lines in ([], [
            b"2.000 I 7 loader vulkan: 600 frames presented",
            b"2.100 I 7 jni onPlayCompleted",
            b"2.200 D 7 jni call " + METHOD + b"()",
        ]):
            result = summarize(lines)
            self.assertEqual(result["video_presentation"], "unverified")
            self.assertEqual(result["intro"]["unhandled_start"], 0)

    def test_unrelated_lines_are_ignored(self):
        result = summarize([
            b"untrusted prefix " + WARNING + INTRO + b'")',
            PROBE + b"unimplemented " + METHOD + b'("' + INTRO + b'")',
            PROBE + b"stat(/demo/OtherVideo/Login/login_part1_in.mp4) failed",
        ])
        self.assertEqual(result, summarize([]))

    def test_loader_skipped_files_are_counted_by_path_only(self):
        prefix = b"  3.100 I 26 loader     video: "
        result = summarize([
            prefix + b"/demo/" + INTRO + b", 1 loop(s): not played\r\n",
            prefix + LOOP.replace(b"/", b"\\") + b", -1 loop(s): not played\n",
            prefix + b"/unrelated, \xff/sample.mp4, 0 loop(s): not played",
        ])
        self.assertEqual(result["not_played"], {"intro": 1, "loop": 1, "other": 1})
        self.assertEqual(result["unclassified_unhandled_start"], 0)
        self.assertEqual(result["completion_notice"], 0)
        self.assertNotIn("sample.mp4", json.dumps(result))

    def test_completion_is_not_attributed_to_a_start(self):
        notice = b"2.150 I 7 loader video: -> OnNotify(onPlayCompleted)\r\n"
        start = b"2.100 I 7 loader video: " + LOOP + b", 0 loop(s): not played"
        for lines in ([notice], [start, notice, notice]):
            result = summarize(lines)
            self.assertEqual(result["completion_notice"], lines.count(notice))
            self.assertEqual(result["not_played"]["intro"], 0)
            self.assertEqual(result["video_presentation"], "unverified")

    def test_distinct_notification_failures(self):
        result = summarize([
            b"0.120 W 5 loader video: CCLive.OnNotify not exported",
            b"1.050 W 7 loader video: no thread to report the end from; the launcher will wait for it",
        ])
        self.assertEqual(result["notify_unavailable"], 1)
        self.assertEqual(result["report_thread_failed"], 1)
        self.assertEqual(result["completion_notice"], 0)

    def test_malformed_or_echoed_video_markers_are_ignored(self):
        lines = [
            b"2.100 I 7 jni video: -> OnNotify(onPlayCompleted)",
            b"2.100 I 7 loader video: -> OnNotify(onPlayCompleted) extra",
            b"2.100 I 7 loader video: " + INTRO + b", loop(s): not played",
            b"2.100 I 7 loader video: " + LOOP + b", 1 loop(s): not pla",
            b"2.100 I 7 loader echo video: CCLive.OnNotify not exported",
        ]
        self.assertEqual(summarize(lines), summarize([]))
