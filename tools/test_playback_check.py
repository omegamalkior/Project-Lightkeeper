"""Synthetic, offline regression tests for playback_check."""

import codecs
import io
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


class CurrentPlayerTests(unittest.TestCase):
    @staticmethod
    def log(*messages):
        return summarize(b"  1.500 I     7 loader     video: " + msg + b"\r\n" for msg in messages)

    finish = b"-> OnNotify(onPlayCompleted, finish)"

    def test_failed_start_can_still_notify_completion(self):
        result = self.log(INTRO + b", 1 loop(s)", b"-> OnNotify(prepare)", b"-> OnNotify(open)",
                          b"-> OnNotify(buffer:100)", b"cannot be decoded (0x12ab)",
                          b"not played", self.finish)
        self.assertEqual(result["completion_notice"], 1)
        self.assertEqual(result["player"], {
            "requests_intro": 1, "prepare_notice": 1, "open_notice": 1, "buffer_notice": 1,
            "decode_failed": 1, "not_played": 1,
        })
        self.assertEqual(result["not_played"], {"intro": 0, "loop": 0, "other": 0})
        self.assertEqual(result["video_presentation"], "unverified")
        self.assertNotIn("login_part", json.dumps(result))

    def test_late_frames_and_game_stop_are_not_a_user_skip(self):
        result = self.log(LOOP + b", -1 loop(s)", b"640x360, 3.50 s",
                          b"sound 48000 Hz, 2 channel(s)", b"8 pictures shown, 2 skipped",
                          b"1 pictures shown, 0 skipped, stopped by the game")
        self.assertEqual(result["player"], {
            "requests_loop": 1, "media_format": 1, "sound_format": 1,
            "frame_reports": 2, "frame_callbacks": 9, "late_frames": 2, "stopped_by_game": 1,
        })
        self.assertEqual(result["completion_notice"], 0)
        self.assertEqual(result["video_presentation"], "unverified")

    def test_zero_frame_report_is_distinct_from_no_report(self):
        report = self.log(b"0 pictures shown, 0 skipped")
        self.assertEqual(report["player"], {"frame_reports": 1, "frame_callbacks": 0, "late_frames": 0})
        self.assertEqual(report["video_presentation"], "unverified")
        self.assertNotIn("player", self.log(self.finish))

    def test_multiple_requests_do_not_own_pathless_outcomes(self):
        result = self.log(INTRO + b", 1 loop(s)", b"sample, two.mp4, 0 loop(s)",
                          b"not played", self.finish, self.finish, b"-> OnNotify(onPlayCompleted)")
        self.assertEqual(result["player"], {"requests_intro": 1, "requests_other": 1, "not_played": 1})
        self.assertEqual(result["completion_notice"], 3)
        self.assertEqual(result["not_played"], {"intro": 0, "loop": 0, "other": 0})
        self.assertEqual(result["video_presentation"], "unverified")
        self.assertNotIn("sample", json.dumps(result))

    def test_current_player_failure_modes(self):
        result = self.log(b"read of 64 at 4294967296 gave -1", b"decoding stopped (0x1)",
                          b"no sound output", b"no sound track", b"Media Foundation is not available",
                          b"no thread to play it; the game will wait for it",
                          b"the engine lacks a CCLive function: no videos")
        self.assertEqual(result["player"], {
            "read_failed": 1, "decode_stopped": 1, "no_sound_output": 1, "no_sound_track": 1,
            "decoder_unavailable": 1, "play_thread_failed": 1, "player_unavailable": 1,
        })
        self.assertEqual(result["report_thread_failed"], 0)
        self.assertEqual(result["video_presentation"], "unverified")

    def test_only_exact_loader_markers_are_counted(self):
        ignored = self.log(self.finish + b" extra", b"not played:", b"0 pictures shown, 2 skipped ...",
                           b"1 pictures shown, " + b"9" * 5000 + b" skipped",
                           b"bad, loop(s)", b"640x360, unknown s", b"read of 10 at 0 gave 0 extra",
                           b"volume 0")
        self.assertEqual(ignored, summarize([]))
        self.assertEqual(summarize([b"1.100 I 7 jni video: " + self.finish]), summarize([]))

    def test_windows_log_encodings_keep_first_request_and_finish(self):
        from playback_check import summarize_log_file
        log = ("0.100 I 7 loader video: sample, 1 loop(s)\r\n"
               "0.150 W 7 loader video: not played\r\n"
               "0.200 I 7 loader video: -> OnNotify(onPlayCompleted, finish)")
        for codec, signature in (("utf-8", b""), ("utf-8-sig", b""),
                                 ("utf-16-le", codecs.BOM_UTF16_LE),
                                 ("utf-16-be", codecs.BOM_UTF16_BE)):
            with self.subTest(codec=codec):
                stream = io.BytesIO(signature + log.encode(codec))
                result = summarize_log_file(stream)
                self.assertFalse(stream.closed)
                self.assertEqual(result["player"], {"requests_other": 1, "not_played": 1})
                self.assertEqual(result["completion_notice"], 1)
                self.assertEqual(result["video_presentation"], "unverified")

    def test_a_signature_is_only_special_at_the_file_start(self):
        from playback_check import summarize_log_file
        row = b"0.100 I 7 loader video: not played"
        for body in (b"", codecs.BOM_UTF8, codecs.BOM_UTF16_LE, b"unrelated\n" + codecs.BOM_UTF8 + row):
            self.assertEqual(summarize_log_file(io.BytesIO(body)), summarize([]))

    def test_silent_audio_video_sound_format(self):
        silent = self.log(b"sound 48000 Hz, 2 channel(s) (silent)")
        self.assertEqual(silent["player"], {"sound_format": 1, "sound_silent": 1})
        self.assertEqual(silent["video_presentation"], "unverified")
        normal = self.log(b"sound 48000 Hz, 2 channel(s)")
        self.assertEqual(normal["player"], {"sound_format": 1})
        malformed = self.log(b"sound 48000 Hz, 2 channel(s) (silent) extra",
                             b"sound 48000 Hz, 2 channel(s)(silent)")
        self.assertEqual(malformed, summarize([]))


class PlaybackEventTests(unittest.TestCase):
    @staticmethod
    def event(kind, ms, **fields):
        return dict(event=kind, ms=ms, run=1, **fields)

    def check_events(self, *events):
        from playback_check import summarize_events
        result = summarize_events(json.dumps(item).encode() for item in events)
        self.assertEqual(result["video_presentation"], "unverified")
        return result

    def started(self, **fields):
        return [
            self.event("start", 100, **fields),
            self.event("frame", 102, pts_ms=0),
            self.event("frame", 112, pts_ms=10),
        ]

    def test_trigger_file_and_notice_cannot_start_or_complete(self):
        r = self.check_events(self.event("trigger", 1), self.event("file", 2, name="example.mp4"),
                              self.event("notice", 3), self.event("notice", 4))
        self.assertFalse(r["started"])
        self.assertIsNone(r["terminal"])
        self.assertFalse(r["returned"])
        self.assertEqual(r["sequence"], "incomplete")
        self.assertNotIn("example.mp4", json.dumps(r))

    def test_start_is_distinct_from_completion_and_return(self):
        a = self.check_events(*self.started())
        b = self.check_events(*self.started(), self.event("complete", 130))
        self.assertTrue(a["started"])
        self.assertIsNone(a["terminal"])
        self.assertEqual(b["terminal"], "complete")
        self.assertFalse(b["returned"])
        self.assertEqual(b["sequence"], "incomplete")

    def test_natural_end_requires_advancing_samples(self):
        for samples in ([], [self.event("frame", 101, pts_ms=4), self.event("frame", 102, pts_ms=4)]):
            r = self.check_events(self.event("start", 100), *samples,
                                  self.event("complete", 130), self.event("return", 131))
            self.assertIn("no_frame_progress", r["issues"])
            self.assertEqual(r["sequence"], "inconsistent")

    def test_first_terminal_is_preserved_and_duplicates_are_flagged(self):
        for first in ("complete", "skip"):
            for second in ("complete", "skip"):
                with self.subTest(first=first, second=second):
                    r = self.check_events(*self.started(), self.event(first, 130),
                                          self.event(second, 131), self.event("return", 140))
                    self.assertEqual(r["terminal"], first)
                    key = "duplicate_terminal" if first == second else "conflicting_terminal"
                    self.assertEqual(r["issues"], {key: 1})
                    self.assertEqual(r["sequence"], "inconsistent")

    def test_caption_offsets_are_relative_to_start(self):
        r = self.check_events(*self.started(captions_ms=[15, 25, 40]),
                              self.event("caption", 115, cue=0), self.event("caption", 123, cue=1),
                              self.event("caption", 149, cue=2), self.event("complete", 160),
                              self.event("return", 165))
        self.assertEqual(r["sequence"], "consistent")
        self.assertEqual(r["captions"], {"observed": 3, "missing": 0, "early": 1,
                                         "late": 1, "max_abs_ms": 9})
        self.assertTrue(r["returned"])

    def test_skipping_exempts_only_future_cues(self):
        for ms, missing in ((110, 0), (120, 0), (130, 1)):
            r = self.check_events(self.event("start", 100, captions_ms=[20, 60]),
                                  self.event("skip", ms), self.event("return", 170))
            self.assertEqual(r["terminal"], "skip")
            self.assertEqual(r["captions"]["missing"], missing)
            self.assertEqual(r["sequence"], "inconsistent" if missing else "consistent")

    def test_early_finish_and_late_or_repeated_caption(self):
        r = self.check_events(*self.started(captions_ms=[15, 90]),
                              self.event("caption", 115, cue=0), self.event("caption", 116, cue=0),
                              self.event("complete", 170), self.event("caption", 190, cue=1),
                              self.event("return", 200))
        self.assertEqual(r["captions"]["missing"], 1)
        self.assertEqual(r["captions"]["observed"], 1)
        self.assertEqual(r["issues"], {"duplicate_caption": 1, "after_terminal": 1,
                                       "missing_caption": 1})

    def test_orphan_and_repeated_events_cannot_repair_a_sequence(self):
        r = self.check_events(self.event("complete", 5), self.event("return", 6))
        self.assertIsNone(r["terminal"])
        self.assertFalse(r["returned"])
        self.assertEqual(r["issues"], {"before_start": 2})
        r = self.check_events(*self.started(), self.event("start", 119), self.event("return", 120),
                              self.event("skip", 121), self.event("return", 130), self.event("return", 131))
        self.assertEqual(r["issues"], {"duplicate_start": 1, "early_return": 1, "duplicate_return": 1})

    def test_bad_clock_mixed_attempt_and_malformed_records_are_rejected(self):
        for item in (dict(event="return", run=2, ms=120), self.event("skip", 90),
                     self.event("frame", 101, pts_ms=False), self.event("caption", 102, cue=-1),
                     self.event("skip", "100"), self.event("unexpected", 105)):
            with self.subTest(event=item["event"]), self.assertRaises(ValueError):
                self.check_events(self.event("start", 100), item)

    def test_ambiguous_file_or_trigger_cannot_become_a_finish(self):
        from playback_check import summarize_events
        for hint in (b"file", b"trigger"):
            rows = [json.dumps(item).encode() for item in self.started()]
            rows.append(b'{"run":1,"event":"' + hint + b'","event":"complete","ms":130}')
            rows.append(b'{"run":1,"event":"return","ms":140}')
            with self.subTest(hint=hint), self.assertRaises(ValueError):
                summarize_events(rows)

    def test_missing_plan_differs_from_a_confirmed_empty_plan(self):
        for fields, missing in (({}, None), ({"captions_ms": []}, 0)):
            r = self.check_events(*self.started(**fields), self.event("complete", 130),
                                  self.event("return", 140))
            self.assertEqual(r["captions"]["missing"], missing)
            self.assertIsNone(r["captions"]["max_abs_ms"])

    def test_frame_regression_and_unknown_caption(self):
        r = self.check_events(*self.started(captions_ms=[20]), self.event("frame", 114, pts_ms=5),
                              self.event("caption", 115, cue=1), self.event("skip", 116),
                              self.event("return", 117))
        self.assertEqual(r["issues"], {"frame_regression": 1, "unknown_caption": 1})
        self.assertEqual(r["sequence"], "inconsistent")

    def test_non_json_numbers_are_invalid_even_in_ignored_fields(self):
        from playback_check import summarize_events
        for value in (b"NaN", b"Infinity", b"-Infinity"):
            row = b'{"run":1,"ms":1,"event":"notice","extra":' + value + b'}'
            with self.subTest(value=value), self.assertRaises(ValueError):
                summarize_events([row])

    def test_invalid_fields_do_not_depend_on_event_order(self):
        start, skip = self.event("start", 1), self.event("skip", 1)
        for bad in (self.event("frame", 1), self.event("caption", 1, cue=-1),
                    self.event("start", 1, captions_ms=False)):
            for prefix in ([], [start], [start, skip]):
                with self.subTest(event=bad["event"], prior=len(prefix)), self.assertRaises(ValueError):
                    self.check_events(*prefix, bad)
        result = self.check_events(self.event("caption", 1, cue=0), start, skip)
        self.assertEqual(result["issues"], {"before_start": 1})

    def test_explicit_unknown_plan_behaves_like_an_absent_plan(self):
        tail = [self.event("skip", 103), self.event("return", 104)]
        missing = self.check_events(self.event("start", 100), *tail)
        unknown = self.check_events(self.event("start", 100, captions_ms=None), *tail)
        self.assertEqual(unknown, missing)
        self.assertIsNone(unknown["captions"]["missing"])
