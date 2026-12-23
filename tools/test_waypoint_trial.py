"""Offline regression checks for range and target identity in the QA panel. -A"""

import unittest

from check_waypoint_trial import shows_range


class PanelRangeTests(unittest.TestCase):
    def test_current_distance_with_optional_direction(self):
        for value in (12, 4, 2, 30):
            with self.subTest(value=value):
                text = f"Step\nAgent  |  {value:.1f} away"
                self.assertTrue(shows_range(text, "Agent", value))
                self.assertTrue(shows_range(text + "  |  X +1.0", "Agent", value))

    def test_stale_or_ambiguous_readings(self):
        for text in (
            "Agent | 12.0 away",
            "Agent | 42.0 away",
            "Guide | 2.0 away",
            "Agent | -2.0 away",
            "Agent | 1.2.0 away",
            "Agent | 2.0 awayward",
            "Agent | 2.0 away | 12.0 away",
            "Agent | 2.0 away\nGuide | 12.0 away",
            "Agent | 2.0 away\nAgent | 2.0 away",
            "Agent\nGuide | 2.0 away",
            "Agent | 2.0",
            "",
        ):
            with self.subTest(text=text):
                self.assertFalse(shows_range(text, "Agent", 2))
