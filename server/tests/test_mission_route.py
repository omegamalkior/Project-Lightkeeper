"""Synthetic checks for the quest-to-reward joins. No client or archive required. -AA"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mission_route import (BaseItem, Unresolved, active_stage, claim_control, prerequisites,
                           prerequisites_met, resolve_stage)


class PrerequisiteTests(unittest.TestCase):
    def test_node_and_task_are_distinct(self):
        task = {"frontTask": ["41:3", "88"]}
        self.assertFalse(prerequisites_met(task, {88}, {41: [1, 2]}))
        self.assertFalse(prerequisites_met(task, {41}, {88: [3]}))
        self.assertTrue(prerequisites_met(task, {88}, {41: [3]}))
        self.assertTrue(prerequisites_met(task, {41, 88}, {}))

    def test_no_predecessor_cannot_auto_admit(self):
        self.assertFalse(prerequisites_met({}, set(), {}))
        self.assertFalse(prerequisites_met({"frontTask": []}, {1}, {}))

    def test_reject_invalid_references(self):
        for bad in ("7:", "5:1:6", " -2", "-1", "2.0", "0", True, {}, None):
            with self.subTest(ref=bad), self.assertRaises(Unresolved):
                prerequisites({"frontTask": [bad]})

    def test_reject_bool_and_float_progress_ids(self):
        self.assertFalse(prerequisites_met({"frontTask": ["1"]}, {True}, {}))
        self.assertFalse(prerequisites_met({"frontTask": ["1"]}, {1.0}, {}))
        self.assertFalse(prerequisites_met({"frontTask": ["1:1"]}, set(), {True: [1]}))
        self.assertFalse(prerequisites_met({"frontTask": ["1:1"]}, set(), {1.0: [1]}))
        self.assertFalse(prerequisites_met({"frontTask": ["1:1"]}, set(), {1: [True]}))
        self.assertFalse(prerequisites_met({"frontTask": ["1:1"]}, set(), {1: [1.0]}))
        self.assertTrue(prerequisites_met({"frontTask": ["1:1"]}, set(), {1: [1]}))


class RewardMappingTests(unittest.TestCase):
    def setUp(self):
        self.inputs = {80: {1: {"ID": 80, "step": 1, "reward": ["revised"]}}}
        self.details = {
            "legacy": {1: {"number": "legacy", "dropID": "8", "dropWeight": 900}},
            "revised": {
                1: {"number": "revised", "dropID": "8", "dropWeight": 11.0},
                2: {"number": "revised", "dropID": "3", "dropWeight": 2},
            },
        }

    def resolve(self):
        return resolve_stage(80, 1, self.inputs, self.details, {})

    def test_uses_only_linked_rows(self):
        result = self.resolve()
        self.assertEqual(result.items, (BaseItem(8, 11), BaseItem(3, 2)))
        self.assertEqual(result.sources, ("revised",))

    def test_amount_changes_do_not_create_a_second_receipt(self):
        receipt = self.resolve().receipt
        self.details["revised"][2]["dropWeight"] = 7
        self.assertEqual(self.resolve().receipt, receipt)

    def test_json_numeric_keys(self):
        self.inputs = {"80": {"1": self.inputs[80][1]}}
        self.assertEqual(self.resolve().items[1], BaseItem(3, 2))
        self.inputs[80] = self.inputs["80"]
        with self.assertRaises(Unresolved):
            self.resolve()

    def test_reject_bool_and_float_table_keys(self):
        for bad_task in (80.0,):
            self.inputs = {bad_task: {1: {"ID": 80, "step": 1, "reward": ["revised"]}}}
            with self.assertRaises(Unresolved):
                self.resolve()
        for bad_step in (True, 1.0):
            self.inputs = {80: {bad_step: {"ID": 80, "step": 1, "reward": ["revised"]}}}
            with self.subTest(step=bad_step), self.assertRaises(Unresolved):
                self.resolve()
        self.inputs = {True: {1: {"ID": 1, "step": 1, "reward": ["revised"]}}}
        with self.assertRaises(Unresolved):
            resolve_stage(1, 1, self.inputs, self.details, {})

    def test_wrong_task_or_missing_stage(self):
        with self.assertRaises(Unresolved):
            resolve_stage(80, 2, self.inputs, self.details, {})
        self.inputs[80][1]["ID"] = 81
        with self.assertRaises(Unresolved):
            self.resolve()

    def test_reject_partial_or_ambiguous_rewards(self):
        for sources in ([], ["missing"], ["revised", "missing"], ["legacy", "legacy"], [True]):
            self.inputs[80][1]["reward"] = sources
            with self.subTest(case=sources), self.assertRaises(Unresolved):
                self.resolve()

    def test_no_fractional_or_weighted_grant(self):
        for changes in ({"dropWeight": 0.75}, {"dropWeight": False}, {"dropWeight": float("inf")},
                        {"dropWeight": -1}, {"deprecated": True}, {"deprecated": None},
                        {"deprecated": 0}, {"deprecated": ""}, {"number": "legacy"},
                        {"Rate": 0.1}, {"Group": 3}, {"dropID": "random"}, {"levelE": 3},
                        {"Rate": True}, {"LV": 5}, {"Weight": 1}):
            original = self.details["revised"][2]
            self.details["revised"][2] = dict(original, **changes)
            with self.subTest(change=changes), self.assertRaises(Unresolved):
                self.resolve()
            self.details["revised"][2] = original

    def test_active_node_uses_idx_and_never_walks_ahead(self):
        nodes = {"first": {"Param": {"idx": 7}, "Output": {"__out__": ["second"]}},
                 "second": {"Param": {"idx": 1}}}
        def grant(node):
            return active_stage(80, node, nodes, self.inputs, self.details, {})
        self.assertEqual(grant("second"), self.resolve())
        for key in ("first", "absent", "", 1, None):
            with self.subTest(key=key), self.assertRaises(Unresolved):
                grant(key)
        for params in ({}, {"idx": True}, {"idx": "1"}, {"idx": -1}):
            nodes["second"]["Param"] = params
            with self.assertRaises(Unresolved):
                grant("second")

    def test_numeric_drop_group_needs_expansion(self):
        for index in (None, {"3": {}}, {3: {}}):
            with self.assertRaises(Unresolved):
                resolve_stage(80, 1, self.inputs, self.details, index)


class ControlTests(unittest.TestCase):
    def test_lookup_and_limit(self):
        row = {"controlId": 9, "number": "quest", "limit": 1,
               "controlNum": 1, "refreshType": 0}
        self.assertEqual(claim_control("quest", {"9": {"quest": row}}), 9)
        for changes in ({"controlId": 8}, {"number": "other"}, {"limit": 2},
                        {"refreshType": 1}, {"controlNum": 2}, {"limit": True}):
            with self.subTest(changes=changes), self.assertRaises(Unresolved):
                claim_control("quest", {9: {"quest": dict(row, **changes)}})
        for table in ({}, {9: {"quest": row, "other": {}}},
                      {9: {"quest": row}, "9": {"quest": row}}, None):
            with self.assertRaises(Unresolved):
                claim_control("quest", table)


if __name__ == "__main__":
    unittest.main()
