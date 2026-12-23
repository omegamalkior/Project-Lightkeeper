"""Selection and destination checks for the local quest module, using only synthetic rows. -A"""

import argparse
from copy import deepcopy
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys
from types import ModuleType
import unittest
from unittest.mock import Mock, patch


def load_quests(checkout):
    # Exercise the real quest code without a gate, table files or a persistent database.
    source = checkout / "server" / "quests.py"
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
        self.module = load_quests(checkout)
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path, help="trusted checkout containing server/quests.py")
    checkout = parser.parse_args().checkout.resolve()
    if not (checkout / "server" / "quests.py").is_file():
        parser.error("this revision does not include the quest module")
    unittest.main(argv=[sys.argv[0]], verbosity=2)
