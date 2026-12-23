"""Selection and destination checks for the local quest module, using only synthetic rows. -A"""

from copy import deepcopy
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys
from types import ModuleType
import unittest
from unittest.mock import Mock, patch


def load_quests():
    # Exercise the real quest code without a gate, table files or a persistent database.
    source = Path(__file__).resolve().parents[1] / "quests.py"
    spec = spec_from_file_location("fixture_quests", source)
    module = module_from_spec(spec)
    gate = ModuleType("gate")
    gate.DB = Mock()
    with patch.dict(sys.modules, gate=gate, combat=ModuleType("combat")):
        spec.loader.exec_module(module)
    return module


def route():
    def step(index, x, after):
        return {"Type": "TaskTargetPos", "Output": {"__out__": [after]},
                "Param": {"idx": index, "guideTargetSpaceNo": 70001, "position": [x, 0, 0]}}

    return {"StartNodeID": "one", "TaskData": {}, "NodeData": {
        "one": step(1, 12, "two"), "two": step(2, 42, "end"),
        "end": {"Type": "TaskFinishNode", "Param": {}}}}


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.module = load_quests()
        self.routes = {key: route() for key in (701, 702, 703)}
        self.module.script = self.routes.get
        self.module.characters = dict
        self.snapshots = []
        self.session = self.session_for({})
        for quest in self.routes:
            self.session.quests.accept(quest)
        self.select(702)

    def session_for(self, avatar):
        class Session(self.module.Handlers):
            avatar_id = b"test"
            spaceno = 70001
            dungeon = False

            def set_props(self, actor, props):
                self.display.update(props)

        session = Session()
        session.avatar = avatar
        session.display = {}
        session.log = Mock()
        session.entity_call = Mock()
        session.set_attr = Mock()
        session.enter_space = Mock()
        self.module.gate.DB.save.side_effect = lambda: self.snapshots.append(deepcopy(avatar))
        session.quests = self.module.Quests(session)
        return session

    def select(self, key):
        self.session.cs_Task__SetTopTask(self.session.avatar_id, key)

    def finish(self, key):
        self.session.quests.finish(key, "one")
        self.session.quests.finish(key, "two")

    def test_other_quest_completion_keeps_selected_quest(self):
        self.finish(703)
        self.assertEqual(self.session.avatar.get("topTask"), 702)
        self.assertEqual(self.session.display["Task_topTask"], 702)

    def test_reentry_keeps_selection_even_if_another_quest_is_listed_first(self):
        self.finish(703)
        restored = self.session_for(deepcopy(self.snapshots[-1]))
        restored.quests.prepare()
        restored.quests.arrive()
        self.assertEqual(restored.display["Task_topTask"], 702)

    def test_late_selection_does_not_restore_a_completed_quest(self):
        self.finish(703)
        self.select(702)
        self.module.gate.DB.save.reset_mock()
        self.select(703)
        self.assertEqual(self.session.avatar["topTask"], 702)
        self.assertEqual(self.session.display["Task_topTask"], 702)
        self.module.gate.DB.save.assert_not_called()

    def test_current_selection_and_clear_still_work(self):
        self.select(701)
        self.assertEqual(self.session.avatar["topTask"], 701)
        self.assertEqual(self.session.display["Task_topTask"], 701)
        self.select(0)
        self.assertEqual(self.session.display["Task_topTask"], 0)
        self.finish(703)
        self.assertFalse(self.session.avatar.get("topTask"))

    def test_active_repeat_quest_can_still_be_selected(self):
        self.finish(703)
        self.session.quests.accept(703)
        self.select(703)
        self.assertEqual(self.session.avatar["topTask"], 703)
        self.assertEqual(self.session.display["Task_topTask"], 703)

    def test_text_id_and_numeric_completion_refer_to_the_same_quest(self):
        self.select("702")
        self.finish(702)
        self.assertNotEqual(str(self.session.avatar.get("topTask")), "702")

    def test_next_quest_does_not_steal_selection_after_a_side_completion(self):
        self.routes[703]["TaskData"]["postTask"] = [704]
        self.routes[704] = route()
        self.finish(703)
        self.assertIn("704", self.session.quests.active())
        self.assertEqual(self.snapshots[-1].get("topTask"), 702)
        self.assertEqual(self.session.display["Task_topTask"], 702)
        self.assertEqual(self.session.avatar.get("topTask"), 702)

    def test_older_completed_selection_is_repaired_on_entry(self):
        self.finish(703)
        self.session.avatar["topTask"] = 703
        restored = self.session_for(deepcopy(self.session.avatar))
        restored.quests.prepare()
        restored.quests.arrive()
        self.assertIn(restored.display["Task_topTask"], (701, 702))
        self.assertEqual(restored.display["Task_topTask"], restored.avatar["topTask"])

    def test_old_invalid_selection_is_not_resaved_on_another_completion(self):
        self.finish(703)
        self.session.avatar["topTask"] = 703
        self.finish(701)
        self.assertNotEqual(self.snapshots[-1].get("topTask"), 703)

    def test_missing_definition_can_return_without_losing_progress(self):
        definition = self.routes.pop(702)
        saved = deepcopy(self.snapshots[-1])
        restored = self.session_for(deepcopy(saved))
        self.module.gate.DB.save.reset_mock()
        restored.quests.prepare()
        restored.quests.arrive()
        self.assertNotIn("Task_topTask", restored.display)
        restored.cs_Task__SetTopTask(restored.avatar_id, 702)
        restored.quests.follow(702)
        restored.enter_space.assert_not_called()
        self.assertEqual(restored.avatar, saved)
        self.routes[702] = definition
        restored.quests.arrive()
        self.assertEqual(restored.display["Task_topTask"], 702)
        restored.quests.follow(702)
        restored.enter_space.assert_called_once_with(70001, [12, 0, 0], 0.0)
        self.module.gate.DB.save.assert_not_called()

    def test_refused_side_completion_preserves_selection_through_retry(self):
        self.check_refused_completion(703, 702)

    def test_refused_selected_completion_clears_only_on_success(self):
        self.check_refused_completion(702, 701)

    def check_refused_completion(self, finishing, expected_on_reopen):
        # A failed final write must roll the selection back with the quest row.
        self.session.quests.finish(finishing, "one")
        before = deepcopy(self.session.avatar)
        stored = deepcopy(self.snapshots)
        self.session.entity_call.reset_mock()
        self.session.set_attr.reset_mock()
        with patch.object(self.module.gate.DB, "save", side_effect=OSError("fixture refusal")):
            with self.assertRaises(OSError):
                self.session.quests.finish(finishing, "two")
        self.assertEqual(self.session.avatar, before)
        self.assertEqual(self.session.display["Task_topTask"], 702)
        self.assertEqual(self.snapshots, stored)
        self.session.entity_call.assert_not_called()
        self.session.set_attr.assert_not_called()

        self.session.quests.finish(finishing, "two")
        self.assertEqual(len(self.snapshots), len(stored) + 1)
        saved = self.snapshots[-1]
        self.assertNotIn(str(finishing), saved["quests"])
        self.assertEqual(saved["questsDone"][str(finishing)], 1)
        if finishing == 702:
            self.assertNotIn("topTask", saved)
        else:
            self.assertEqual(saved.get("topTask"), 702)
        restored = self.session_for(deepcopy(saved))
        restored.quests.prepare()
        restored.quests.arrive()
        self.assertEqual(restored.display["Task_topTask"], expected_on_reopen)

    def test_selection_is_announced_once_after_its_own_objective(self):
        restored = self.session_for(deepcopy(self.snapshots[-1]))
        ready, announced = set(), []

        def record(_actor, path, value):
            if path[0] == "Task_taskData" and value is not None:
                ready.add(path[1])

        def select(_actor, values):
            key = values["Task_topTask"]
            self.assertIn(key, ready)
            announced.append(key)

        restored.set_attr = record
        restored.set_props = select
        restored.quests.prepare()
        restored.quests.arrive()
        self.assertEqual(ready, {701, 702, 703})
        self.assertEqual(announced, [702])

    def test_incomplete_side_rows_do_not_interrupt_another_marker_on_arrival(self):
        for row in ({"node": "retired", "done": []}, {"node": "one"}, {"done": []}, None):
            with self.subTest(row=row):
                saved = deepcopy(self.snapshots[-1])
                saved["quests"]["701"] = row
                restored = self.session_for(deepcopy(saved))
                self.module.gate.DB.save.reset_mock()
                restored.quests.prepare()
                restored.quests.arrive()
                restored.quests.follow(701)
                restored.enter_space.assert_not_called()
                self.assertEqual(restored.quests.choices(b"near"), [])
                self.assertEqual(restored.display["Task_topTask"], 702)
                self.assertEqual(restored.avatar, saved)
                self.module.gate.DB.save.assert_not_called()

    def test_orphaned_selection_cannot_reappear_after_recovery(self):
        saved = deepcopy(self.snapshots[-1])
        saved["topTask"] = 799
        restored = self.session_for(saved)
        self.module.gate.DB.save.reset_mock()
        restored.quests.prepare()
        restored.quests.arrive()
        self.assertEqual(restored.display["Task_topTask"], 701)
        restored.cs_Task__SetTopTask(restored.avatar_id, 799)
        self.assertEqual(saved["topTask"], 701)
        self.assertEqual(restored.display["Task_topTask"], 701)
        self.module.gate.DB.save.assert_not_called()

    def test_only_current_step_guides_and_completion_disables_follow(self):
        session = self.session
        session.quests.follow(702)
        session.enter_space.assert_called_once_with(70001, [12, 0, 0], 0.0)
        session.quests.finish(702, "one")
        session.quests.finish(702, "one")
        session.enter_space.reset_mock()
        session.quests.follow(702)
        session.enter_space.assert_called_once_with(70001, [42, 0, 0], 0.0)
        session.quests.finish(702, "two")
        session.enter_space.reset_mock()
        session.quests.follow(702)
        session.enter_space.assert_not_called()
        self.assertNotEqual(session.avatar.get("topTask"), 702)
        session.set_attr.assert_any_call(session.avatar_id, ["Task_taskData", 702], None)

    def test_missing_destination_does_not_fall_back_to_the_previous_one(self):
        self.session.quests.follow(702)
        self.session.enter_space.reset_mock()
        self.session.quests.finish(702, "one")
        self.routes[702]["NodeData"]["two"]["Param"].pop("position")
        self.session.quests.follow(702)
        self.session.enter_space.assert_not_called()

    # ---- PL-STABILITY-AUDIT-2312 #43 regression & hardening checks -G ----
    def test_completed_repeat_quest_announces_selection_when_reaccepted_same_session(self):
        self.finish(701)
        self.finish(703)
        self.finish(702)
        self.session.display.clear()
        self.session.quests.accept(702)
        self.assertEqual(self.session.avatar.get("topTask"), 702)
        self.assertEqual(self.session.display.get("Task_topTask"), 702)

    def test_same_session_arrive_selects_active_quest_after_tracked_completion_but_keeps_explicit_untrack(self):
        self.finish(702)
        self.session.display.clear()
        self.session.quests.prepare()
        self.session.quests.arrive()
        self.assertEqual(self.session.avatar.get("topTask"), 701)
        self.assertEqual(self.session.display.get("Task_topTask"), 701)
        self.select(0)
        self.session.display.clear()
        self.session.quests.prepare()
        self.session.quests.arrive()
        self.assertEqual(self.session.avatar.get("topTask"), 0)
        self.assertNotIn("Task_topTask", self.session.display)

    def test_text_id_follow_and_finish_and_malformed_top_task_rejected(self):
        self.session.cs_Task__TryTeleport(self.session.avatar_id, "702")
        self.session.enter_space.assert_called_once_with(70001, [12, 0, 0], 0.0)
        self.session.cs_Task__TryFinishTaskNode(self.session.avatar_id, "702", "one")
        self.assertEqual(self.session.avatar["quests"]["702"]["node"], "two")
        for bad in (None, "", [], {}, False, True, "bad", "702.0"):
            with self.subTest(bad=bad):
                self.module.gate.DB.save.reset_mock()
                self.select(bad)
                self.assertEqual(self.session.avatar["topTask"], 702)
                self.module.gate.DB.save.assert_not_called()

    def test_follow_handles_null_npc_and_rejects_nonfinite_or_short_positions(self):
        self.routes[702]["NodeData"]["one"]["Param"]["npc"] = None
        self.session.quests.follow(702)
        self.session.enter_space.assert_called_once_with(70001, [12, 0, 0], 0.0)
        for bad_pos in ([12, float("nan"), 0], [float("inf"), 0, 0], [12, 0], [12, True, 0]):
            with self.subTest(bad_pos=bad_pos):
                self.session.enter_space.reset_mock()
                self.routes[702]["NodeData"]["one"]["Param"]["position"] = bad_pos
                self.session.quests.follow(702)
                self.session.enter_space.assert_not_called()

    def test_corrupted_non_numeric_quest_key_and_missing_script_complete_do_not_crash(self):
        saved = deepcopy(self.snapshots[-1])
        saved["quests"]["bad_key"] = {"node": "one", "done": []}
        saved["questsDone"] = {"legacy_key": 1, "703": 1}
        restored = self.session_for(saved)
        restored.quests.prepare()
        restored.quests.arrive()
        self.assertEqual(restored.display["Task_topTask"], 702)
        self.assertEqual(restored.quests.props()["Task_finishedTaskRecord"], {703: 1})
        self.routes.pop(702)
        restored.quests.complete(702)
        self.assertNotIn("702", restored.avatar["quests"])
        self.assertNotIn("topTask", restored.avatar)

    def test_arrive_batches_nearby_choice_offers_once_per_npc(self):
        saved = deepcopy(self.snapshots[-1])
        restored = self.session_for(saved)
        restored.position = (0, 0, 0)
        self.module.characters = lambda: {"desk": {"position": (0, 0, 0)}}
        restored.quests.prepare()
        restored.quests.people = {b"near": "desk"}
        restored.quests.arrive()
        offers = [c for c in restored.entity_call.call_args_list
                  if c.args[0] == "InteractAvatar.OnReciveInteractChoiceList"]
        self.assertEqual(len(offers), 1)


if __name__ == "__main__":
    unittest.main()
