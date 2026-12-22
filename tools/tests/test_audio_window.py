"""Offline mixer interval regression tests with invented log records. -AA"""

import io
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from audio_window import summarize


def frame(t, number):
    return f"  {t}.000 I 1 loader  vulkan: capture at 1 s (run time 3.0 s) is frame {number}\r\n"


def stats(t, n, peak, player="A", errors=0):
    return (f"{t}.000 D 2 loader  audio stats: player={player} submitted={n + 4} completed={n} "
            f"queued=4 empty=0 errors={errors} peak16={peak}\n")


def window(*lines):
    raw = "".join([frame(10, 20), *lines, frame(40, 30)]).encode()
    return summarize(io.BytesIO(raw), 20, 30)


class AudioWindow(unittest.TestCase):
    def test_excludes_peaks_and_counts_crossing_first_frame(self):
        r = window(stats(11, 90, 200), stats(16, 94, 0))
        self.assertEqual((r["completed"], r["peak16"]), (4, 0))

    def test_players_are_independent(self):
        r = window(stats(11, 900, 0), stats(12, 1, 0, "B"), stats(16, 915, 111),
                   stats(17, 3, 222, "B", 1))
        self.assertEqual((r["completed"], r["write_errors"], r["peak16"]), (17, 1, 222))
        self.assertEqual(r["player_intervals"], 2)

    def test_reused_player_and_unknown_sample_format(self):
        r = window(stats(11, 20, 100), "14.000 I 1 loader  audio: player A destroyed\n",
                   stats(15, 0, -1), stats(21, 9, -1))
        self.assertIsNone(r["peak16"])
        self.assertEqual(r["completed"], 9)

    def test_skips_oversized_lines_in_full(self):
        r = window("x" * 4096 + stats(11, 40, 15), stats(12, 42, 100))
        self.assertEqual((r["reports"], r["player_intervals"]), (1, 0))
        self.assertIsNone(r["peak16"])

    def test_rejects_resets_and_reversed_times(self):
        for t, count in [(18, 4), (12, 20), (40, 20)]:
            with self.subTest(t=t), self.assertRaises(ValueError):
                window(stats(13, 12, 0), stats(t, count, 0))

    def test_requires_unique_boundaries(self):
        with self.assertRaises(ValueError):
            window(frame(12, 20))
        with self.assertRaises(ValueError):
            summarize(io.BytesIO(frame(1, 2).encode()), 2, 3)


if __name__ == "__main__":
    unittest.main()
