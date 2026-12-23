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

    def test_disappearing_or_substituted_wall(self):
        self.frames[4].update(focus=[0, 1, -1.1], eye=[0, 1, 2.9], boxes=[])
        self.assertIn("no consistent fixed wall across the five views", check(self.data))
        changed = example()
        changed["frames"][2]["boxes"] = [[[-3, -2, 0.1], [3, 4, 0.2]]]
        self.assertIn("no consistent fixed wall across the five views", check(changed))

    def test_reordering_and_moving_props_do_not_replace_wall(self):
        self.frames[1]["boxes"].insert(0, [[4, 1, 2], [5, 2, 3]])
        self.frames[2]["boxes"].append([[6, 1, 2], [7, 2, 3]])
        self.assertEqual(check(self.data), [])

    def test_walk_cannot_end_beyond_wall(self):
        self.frames[4].update(focus=[0, 1, 3], eye=[0, 1, 7])
        self.assertIn("away: straight walk crosses the fixed wall", check(self.data))

    def test_walking_past_wall_end_is_not_retreat(self):
        for z in (-1, -0.9, -1.04, -1.05):
            with self.subTest(z=z):
                self.frames[4].update(focus=[6, 1, z], eye=[6, 1, z + 4])
                self.assertEqual(check(self.data), [
                    "away: insufficient retreat along the approach axis"])
        self.frames[4].update(focus=[6, 1, -1.05000001], eye=[6, 1, 2.94999999])
        self.assertEqual(check(self.data), [])

    def test_recovery_on_a_different_axis_after_failure(self):
        clean = example()
        for frame in clean["frames"]:
            for point in [frame["eye"], frame["focus"], *frame["boxes"][0]]:
                point[0], point[2] = point[2], point[0]
        clean["frames"][-1].update(focus=[-1, 1, 6], eye=[3, 1, 6])
        self.assertIn("away: insufficient retreat along the approach axis", check(clean))
        clean["frames"][-1].update(focus=[-7, 1, 0], eye=[-3, 1, 0])
        self.assertEqual(check(clean), [])

    def test_reversed_aim_is_not_a_clear_third_person_view(self):
        self.frames[2]["eye"][2] = -1.5
        self.assertIn("aim: eye moved ahead of the fixed-heading player", check(self.data))

    def test_offset_tolerance_includes_exact_boundary(self):
        self.frames[3]["eye"][2] = -0.25
        self.assertEqual(check(self.data), [])
        self.frames[3]["eye"][2] += 1e-14
        self.assertIn("release: offset differs from wall", check(self.data))
        self.frames[3]["eye"][2] += 1e-8
        self.assertIn("release: offset differs from wall", check(self.data))
        self.data["tolerance"] = 0
        self.frames[3]["eye"][2] = -0.3 + 1e-12
        self.assertIn("release: offset differs from wall", check(self.data))

    def test_offset_boundary_after_subtraction(self):
        self.frames[0]["eye"][1] = 0.95
        self.assertEqual(check(self.data), [])

    def test_exact_tolerance_boundaries_at_large_world_coordinates(self):
        for shift in (100000, -100000):
            with self.subTest(shift=shift):
                base = json.loads(json.dumps(example()))
                for frame in base["frames"]:
                    frame["focus"][2] += shift
                    frame["eye"][2] += shift
                    for box in frame["boxes"]:
                        box[0][2] += shift
                        box[1][2] += shift
                self.assertEqual(check(base), [])

                wz = base["frames"][1]["focus"][2]
                side_tol = json.loads(json.dumps(base))
                side_tol["frames"][4].update(
                    focus=[6, 1, wz - 0.05], eye=[6, 1, wz - 0.05 + 4])
                self.assertEqual(check(side_tol), [
                    "away: insufficient retreat along the approach axis"])

                rel_tol = json.loads(json.dumps(base))
                rel_tol["frames"][3]["eye"][2] = rel_tol["frames"][1]["eye"][2] + 0.05
                self.assertEqual(check(rel_tol), [])

                aim_tol = json.loads(json.dumps(base))
                aim_tol["frames"][2]["focus"][2] = wz - 0.05
                aim_tol["frames"][2]["eye"][2] -= 0.05
                self.assertEqual(check(aim_tol), [])

                short_open = json.loads(json.dumps(base))
                short_open["frames"][0]["focus"][2] = wz - 0.05
                short_open["frames"][0]["eye"][2] = wz - 0.05 + 4
                self.assertIn("open: no measurable walk", check(short_open))
        self.assertTrue(tool["outside"](
            [9007199254740993, 0, 0], [9007199254740992, 0, 0], 0.05))

    def test_diagonal_lateral_step_at_exact_tolerance(self):
        wall = [[3.8, -2, 5.0], [7.0, 4, 8.0]]
        base = {
            "margin": 0.1,
            "tolerance": 0.05,
            "frames": [
                {"phase": "open", "aiming": False, "focus": [0, 1, 0], "eye": [1.8, 1, 2.4], "boxes": [wall]},
                {"phase": "wall", "aiming": False, "focus": [3, 1, 4], "eye": [3.42, 1, 4.56], "boxes": [wall]},
                {"phase": "aim", "aiming": True, "focus": [3, 1, 4], "eye": [3.3, 1, 4.4], "boxes": [wall]},
                {"phase": "release", "aiming": False, "focus": [3, 1, 4], "eye": [3.42, 1, 4.56], "boxes": [wall]},
                {"phase": "away", "aiming": False, "focus": [-3, 1, -4], "eye": [-1.2, 1, -1.6], "boxes": [wall]},
            ],
        }
        self.assertEqual(check(base), [])
        for lateral in (-1000000, -10000, 10000, 1000000):
            with self.subTest(lateral=lateral):
                case = json.loads(json.dumps(base))
                fx = 3 - 0.03 + lateral * (-0.8)
                fz = 4 - 0.04 + lateral * 0.6
                case["frames"][4].update(focus=[fx, 1, fz], eye=[fx + 1.8, 1, fz + 2.4])
                self.assertEqual(check(case), [
                    "away: insufficient retreat along the approach axis"])

    def test_parallel_and_diagonal_contacts_at_large_world_coordinates(self):
        off = 10000000
        self.assertTrue(intersects([off + 0.3, 0, 0.5], [off + 0.3, 1, 0.5],
                                   [[off + 0.4, 0, 0], [off + 1.0, 1, 1]], 0.1))
        self.assertFalse(intersects([off + 0.3, 0, 0.5], [off + 0.3, 1, 0.5],
                                    [[off + 0.4, 0, 0], [off + 1.0, 1, 1]], 0.1 - 1e-8))
        self.assertTrue(intersects([off - 0.2, 0.5, 0.5], [off + 1.0, -0.7, 0.5],
                                   [[off + 0.5, 0, 0], [off + 1.5, 1, 1]], 0.1))
        self.assertFalse(intersects([off - 0.2, 0.5, 0.5], [off + 1.0, -0.7, 0.5],
                                    [[off + 0.5, 0, 0], [off + 1.5, 1, 1]], 0.1 - 1e-8))

    def test_decimal_corner_and_parallel_contacts_in_both_directions(self):
        for a, b, box in [
                ([-0.2, 0.5, 0.5], [1, -0.7, 0.5], [[0.5, 0, 0], [1.5, 1, 1]]),
                ([0.3, 0, 0.5], [0.3, 1, 0.5], [[0.4, 0, 0], [1, 1, 1]])]:
            for start, end in ((a, b), (b, a)):
                with self.subTest(start=start, end=end):
                    self.assertTrue(intersects(start, end, box, 0.1))
                    self.assertFalse(intersects(start, end, box, 0.1 - 1e-8))

    def test_segment_bounds_and_direction(self):
        box = [[0, 0, 0], [1, 1, 1]]
        self.assertTrue(intersects([3, 1, 1], [-1, 1, 1], box, 0))
        self.assertFalse(intersects([3, 1, 1], [2, 1, 1], box, 0))
        self.assertFalse(intersects([-1, 2, 1], [3, 2, 1], box, 0))

    def test_reject_ambiguous_json_before_scoring(self):
        source = json.dumps(self.data)
        samples = [
            source.replace('"frames":', '"frames": [], "frames":', 1),
            source.replace('"aiming": false', '"aiming": true, "aiming": false', 1),
            source.replace('"aiming": false', '"aiming": false, "aiming": true', 1),
            source.replace('"margin": 0.1', '"margin": 0, "margin": 0.1', 1),
            source.replace('"frames":', '"extra": NaN, "frames":', 1),
            source.replace('"margin": 0.1', '"margin": -1e-324', 1),
            source.replace('0.25', '0.25000000000000001', 1),
        ]
        for number, text in enumerate(samples):
            with self.subTest(sample=number), self.assertRaises(ValueError):
                tool["parse_trace"](text)
        valid = tool["parse_trace"](source.replace("0.25", "2.50e-1", 1))
        self.assertEqual(check(valid), [])
        self.assertEqual(tool["parse_trace"]("9007199254740993.0"), 9007199254740993)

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
