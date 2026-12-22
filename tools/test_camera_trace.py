"""Offline regression checks for camera_trace.py. No client files needed."""

import json
from pathlib import Path
import runpy
import unittest


tool = runpy.run_path(str(Path(__file__).with_name("camera_trace.py")))
check, example, intersects = (tool[name] for name in ("check", "example", "intersects"))


class CameraTraceTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(json.dumps(example()))
        self.frames = self.data["frames"]

    def test_clearance_and_relative_recovery(self):
        self.assertEqual(check(self.data), [])

    def test_thin_wall_between_endpoints(self):
        self.frames[1]["eye"][2] = 1
        self.assertIn("wall: blocked sightline or margin at box 0", check(self.data))

    def test_ceiling_and_corner_margin(self):
        # The eye is clear, but the expanded corner touches its protected area.
        self.frames[2]["boxes"].append([[0.05, 1.05, -0.6], [3, 2, -0.1]])
        self.assertEqual(check(self.data), ["aim: blocked sightline or margin at box 1"])
        self.data["margin"] = 0
        self.assertEqual(check(self.data), [])

    def test_moving_obstacle_during_release(self):
        self.frames[3]["boxes"].append([[-1, 0, -0.9], [1, 2, -0.8]])
        self.assertEqual(check(self.data), ["release: blocked sightline or margin at box 1"])

    def test_releasing_aim_and_restoring_distance_are_separate(self):
        self.frames[3]["aiming"] = True
        self.frames[4]["eye"][2] = -6
        self.assertEqual(check(self.data), [
            "release: unexpected aim state", "away: offset differs from open"])

    def test_changed_wall_offset_on_release(self):
        self.frames[3]["eye"][2] -= 0.3
        self.assertEqual(check(self.data), ["release: offset differs from wall"])

    def test_no_wall_is_not_a_pass(self):
        self.frames[1]["boxes"] = []
        self.assertEqual(check(self.data), ["wall: wall does not block the open reference"])

    def test_fixed_anchor_is_required(self):
        self.frames[2]["focus"][0] += 0.2
        self.assertIn("aim: focus moved during stationary check", check(self.data))

    def test_segment_bounds_and_direction(self):
        box = [[0, 0, 0], [1, 1, 1]]
        self.assertTrue(intersects([3, 1, 1], [-1, 1, 1], box, 0))
        self.assertFalse(intersects([3, 1, 1], [2, 1, 1], box, 0))
        self.assertFalse(intersects([-1, 2, 1], [3, 2, 1], box, 0))

    def test_incomplete_or_invalid_observations(self):
        for key, value in (("phase", "away"), ("eye", [0, 1, float("nan")]),
                           ("aiming", 0), ("boxes", [[[1, 1, 1], [0, 0, 0]]])):
            with self.subTest(key=key), self.assertRaises(ValueError):
                data = example()
                data["frames"][0][key] = value
                check(data)
        with self.assertRaises(ValueError):
            check({"margin": 0, "tolerance": 0, "frames": self.frames[:-1]})


if __name__ == "__main__":
    unittest.main()
