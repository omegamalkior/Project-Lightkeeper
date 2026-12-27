"""Selection and destination checks for the quest engine, using only synthetic rows: a real session without a wire and a
disposable store. -A"""

from copy import deepcopy
import math
import os
import unittest
from unittest.mock import Mock, patch

from _quest_fixture import QuestCase

HERE = 70001
MAIN = 4  # quests.MAIN: a quest of the story


def route():
    def step(index, x, after):
        return {"Type": "TaskTargetPos", "Output": {"__out__": [after]},
                "Param": {"idx": index, "guideTargetSpaceNo": HERE, "position": [x, 0, 0]}}

    return {"StartNodeID": "one", "TaskData": {}, "NodeData": {
        "one": step(1, 12, "two"), "two": step(2, 42, "end"),
        "end": {"Type": "TaskFinishNode", "Param": {}, "Output": {}}}}


class SelectionTests(QuestCase):
    CHARACTER = {"quests": {}, "questsDone": {}}

    def setUp(self):
        super().setUp()
        self.scripts.update({key: route() for key in (701, 702, 703)})
        self.forget_tables()
        for quest in (701, 702, 703):
            self.q.accept(quest)
        self.select(702)

    def login(self):
        self.session = self.actor
        self.session.spaceno = HERE
        self.display = {}
        self.session.set_props = lambda actor, props: self.display.update(props)
        self.session.enter_space = Mock()

    @staticmethod
    def quest_state(character):
        """What the quests keep of a character. (Other parts note things of their own when he arrives: the Handbook.)"""
        return {name: character.get(name) for name in ("quests", "questsDone", "topTask", "switches")}

    def followed(self):
        """The quest that the client has as the followed one: from the login, or as it was told since."""
        return self.display.get("Task_topTask", self.at_login["Task_topTask"])

    def reenter(self, saved=None):
        """He logs in again (saved: with this character instead of the saved one) and arrives."""
        self.open(saved)
        self.start()

    def select(self, key):
        self.session.cs_Task__SetTopTask(b"fixture", key)

    def finish(self, key):
        self.q.finish(key, "one")
        self.q.finish(key, "two")

    def test_other_quest_completion_keeps_selected_quest(self):
        self.finish(703)
        self.assertEqual(self.session.avatar.get("topTask"), 702)
        self.assertEqual(self.followed(), 702)

    def test_reentry_keeps_selection_even_if_another_quest_is_listed_first(self):
        self.finish(703)
        self.reenter()
        self.assertEqual(list(self.session.avatar["quests"]), ["701", "702"])
        self.assertEqual(self.followed(), 702)
        self.assertEqual(self.session.avatar["topTask"], 702)

    def test_late_selection_does_not_restore_a_completed_quest(self):
        self.finish(703)
        self.select(702)
        written = len(self.commits)
        self.select(703)
        self.assertEqual(self.session.avatar["topTask"], 702)
        self.assertEqual(self.followed(), 702)
        self.assertEqual(len(self.commits), written)

    def test_current_selection_and_clear_still_work(self):
        self.select(701)
        self.assertEqual(self.session.avatar["topTask"], 701)
        self.assertEqual(self.followed(), 701)
        self.select(0)
        self.assertEqual(self.followed(), 0)
        self.finish(703)
        self.assertFalse(self.session.avatar.get("topTask"))
        self.assertEqual(self.followed(), 0)

    def test_active_repeat_quest_can_still_be_selected(self):
        self.finish(703)
        self.q.accept(703)
        self.select(703)
        self.assertEqual(self.session.avatar["topTask"], 703)
        self.assertEqual(self.followed(), 703)

    def test_text_id_and_numeric_completion_refer_to_the_same_quest(self):
        self.select(701)
        self.select("702")
        self.assertEqual(self.session.avatar["topTask"], 702)
        self.finish(702)
        self.assertNotEqual(str(self.session.avatar.get("topTask")), "702")
        self.assertNotEqual(self.followed(), 702)

    def test_next_quest_does_not_steal_selection_after_a_side_completion(self):
        self.scripts[703]["TaskData"]["postTask"] = [704]
        self.scripts[704] = route()
        self.scripts[704]["TaskData"]["autoGet"] = 1
        self.forget_tables()
        self.finish(703)
        self.assertIn("704", self.q.active())
        self.assertEqual(self.saved().get("topTask"), 702)
        self.assertEqual(self.followed(), 702)
        self.assertEqual(self.session.avatar.get("topTask"), 702)

    def test_older_completed_selection_is_repaired_on_entry(self):
        self.finish(703)
        stale = deepcopy(self.saved())
        stale["topTask"] = 703
        self.reenter(stale)
        self.assertIn(self.followed(), (701, 702))
        self.assertEqual(self.followed(), self.session.avatar["topTask"])

    def test_old_invalid_selection_is_not_resaved_after_entry(self):
        self.finish(703)
        stale = deepcopy(self.saved())
        stale["topTask"] = 703
        self.reenter(stale)
        self.commits.clear()
        self.finish(701)
        self.assertTrue(self.commits)
        self.assertTrue(all(written.get("topTask") != 703 for written in self.commits))
        self.assertNotEqual(self.saved().get("topTask"), 703)

    def test_missing_definition_can_return_without_losing_progress(self):
        definition, self.scripts[702] = self.scripts[702], {}
        self.open()
        saved = self.quest_state(deepcopy(self.session.avatar))
        self.start()
        saved["switches"] = deepcopy(self.session.avatar.get("switches"))  # those of his quests, noted at the first arrival
        self.assertNotIn("Task_topTask", self.display)
        self.assertNotIn(702, [call.args[1] for call in self.session.entity_call.call_args_list if call.args[0].startswith("Task.")])
        self.select(702)
        self.q.follow(702)
        self.session.cs_Task__TryFinishTaskNode(b"fixture", 702, "one")
        self.session.enter_space.assert_not_called()
        self.assertEqual(self.quest_state(self.session.avatar), saved)
        self.scripts[702] = definition
        self.forget_tables()
        self.q.arrive()
        self.assertEqual(self.followed(), 702)
        self.assertIn(("Task.StartTaskNodeFromServer", 702, "one"),
                      [call.args[:3] for call in self.session.entity_call.call_args_list])
        self.q.follow(702)
        self.session.enter_space.assert_called_once_with(HERE, [12, 0, 0], 0.0)
        self.gate.DB.save()
        self.assertEqual(self.quest_state(self.saved()), saved)

    def test_refused_side_completion_preserves_selection_through_retry(self):
        self.check_refused_completion(703, 702)

    def test_refused_selected_completion_clears_only_on_success(self):
        self.check_refused_completion(702, 701)

    def check_refused_completion(self, finishing, expected_on_reopen):
        # A failed final write must roll the selection back with the quest row.
        self.q.finish(finishing, "one")
        self.gate.DB.save()
        before, on_disk = deepcopy(self.session.avatar), self.path.read_bytes()
        self.commits.clear()
        self.session.entity_call.reset_mock()
        self.session.set_attr.reset_mock()
        with patch.object(os, "replace", side_effect=OSError("fixture refusal")):
            with self.assertRaisesRegex(OSError, "fixture refusal"):
                self.q.finish(finishing, "two")
        self.assertEqual(self.session.avatar, before)
        self.assertEqual(self.followed(), 702)
        self.assertEqual((self.commits, self.path.read_bytes()), ([], on_disk))
        self.session.entity_call.assert_not_called()
        self.session.set_attr.assert_not_called()

        self.q.finish(finishing, "two")
        saved = self.saved()
        self.assertNotIn(str(finishing), saved["quests"])
        self.assertEqual(saved["questsDone"][str(finishing)], 1)
        if finishing == 702:
            self.assertFalse(saved.get("topTask"))
        else:
            self.assertEqual(saved.get("topTask"), 702)
        for written in self.commits:  # the selection never points at a quest that the same write says is over
            self.assertFalse(written.get("topTask") and str(written["topTask"]) not in written["quests"])
        self.reenter()
        self.assertEqual(self.followed(), expected_on_reopen)

    def test_selection_is_never_announced_before_its_own_objective(self):
        ready, announced = set(), []

        def record(_actor, path, value):
            if path[0] == "Task_taskData" and value is not None:
                ready.add(path[1])

        def select(_actor, values):
            if values.get("Task_topTask"):
                self.assertIn(values["Task_topTask"], ready)
                announced.append(values["Task_topTask"])

        # A new player: the quest that he follows is told after its step.
        self.open({"quests": {}, "questsDone": {}})
        self.session.set_attr, self.session.set_props = record, select
        self.q.accept(701)
        self.q.accept(703)
        self.assertEqual((ready, announced), ({701, 703}, [701]))
        self.select(703)
        self.assertEqual(announced, [701, 703])
        # Back again: the login has the selection, the steps of all his quests follow, and nothing else is announced.
        ready.clear()
        announced.clear()
        self.open()
        self.assertEqual(self.at_login["Task_topTask"], 703)
        self.session.set_attr, self.session.set_props = record, select
        self.start()
        self.assertEqual(ready, {701, 703})
        self.assertEqual(announced, [])

    def test_incomplete_side_rows_do_not_interrupt_another_marker_on_arrival(self):
        base = deepcopy(self.saved())
        for row in ({"node": "retired", "done": []}, {"node": "one"}, {"done": []}, None):
            with self.subTest(row=row):
                saved = deepcopy(base)
                saved["quests"]["701"] = row
                self.open(saved)
                kept = self.quest_state(deepcopy(self.session.avatar))
                self.start()
                kept["switches"] = deepcopy(self.session.avatar.get("switches"))
                self.q.follow(701)
                self.session.cs_Task__TryTeleport(b"fixture", 701)
                self.session.cs_Task__TryFinishTaskNode(b"fixture", 701, "one")
                self.session.cs_Task__PassTask(b"fixture", 701)
                self.session.enter_space.assert_not_called()
                self.assertEqual(self.q.choices(b"near"), [])
                self.assertEqual(self.followed(), 702)
                self.assertEqual(self.quest_state(self.session.avatar), kept)
                self.assertEqual(self.session.avatar["quests"]["701"], row)
                self.gate.DB.save()
                self.assertEqual(self.quest_state(self.saved()), kept)
                started = [call.args[1] for call in self.session.entity_call.call_args_list
                           if call.args[0] == "Task.StartTaskNodeFromServer"]
                self.assertEqual(started, [702, 703])

    def test_orphaned_selection_cannot_reappear_after_recovery(self):
        saved = deepcopy(self.saved())
        saved["topTask"] = 799
        self.reenter(saved)
        self.assertEqual(self.followed(), 701)
        written = len(self.commits)
        self.select(799)
        self.assertEqual(self.session.avatar["topTask"], 701)
        self.assertEqual(self.followed(), 701)
        self.assertEqual(len(self.commits), written)
        self.gate.DB.save()
        self.assertEqual(self.saved()["topTask"], 701)

    def test_only_current_step_guides_and_completion_disables_follow(self):
        session = self.session
        self.q.follow(702)
        session.enter_space.assert_called_once_with(HERE, [12, 0, 0], 0.0)
        self.q.finish(702, "one")
        self.q.finish(702, "one")
        session.enter_space.reset_mock()
        self.q.follow(702)
        session.enter_space.assert_called_once_with(HERE, [42, 0, 0], 0.0)
        self.q.finish(702, "two")
        session.enter_space.reset_mock()
        self.q.follow(702)
        session.enter_space.assert_not_called()
        self.assertNotEqual(session.avatar.get("topTask"), 702)
        session.set_attr.assert_any_call(b"fixture", ["Task_taskData", 702], None)

    def test_missing_destination_does_not_fall_back_to_the_previous_one(self):
        self.q.follow(702)
        self.session.enter_space.reset_mock()
        self.q.finish(702, "one")
        self.scripts[702]["NodeData"]["two"]["Param"].pop("position")
        self.q.follow(702)
        # The step no longer says where it is: he is brought to the usual spot of its place, not to where the last step was.
        self.session.enter_space.assert_called_once()
        space, position, _yaw = self.session.enter_space.call_args.args
        self.assertEqual(space, HERE)
        self.assertEqual(list(position), list(self.gate.SPAWN))
        self.assertNotIn(list(position), ([12, 0, 0], [42, 0, 0]))

    # ---- PL-STABILITY-AUDIT-2312 #43 regression & hardening checks -G ----
    def test_completed_repeat_quest_announces_selection_when_reaccepted_same_session(self):
        self.finish(701)
        self.finish(703)
        self.finish(702)
        self.display.clear()
        self.q.accept(702)
        self.assertEqual(self.session.avatar.get("topTask"), 702)
        self.assertEqual(self.display.get("Task_topTask"), 702)

    def test_next_story_quest_is_followed_after_tracked_completion_but_explicit_untrack_is_kept(self):
        for quest in (701, 702, 703):
            self.scripts[quest]["TaskData"]["taskType"] = MAIN
        self.forget_tables()
        self.finish(702)
        self.assertEqual(self.session.avatar.get("topTask"), 701)
        self.assertEqual(self.display.get("Task_topTask"), 701)
        self.start()
        self.assertEqual(self.session.avatar.get("topTask"), 701)
        self.select(0)
        self.display.clear()
        self.start()
        self.assertEqual(self.session.avatar.get("topTask"), 0)
        self.assertNotIn("Task_topTask", self.display)

    def test_side_quest_is_not_followed_by_itself_after_tracked_completion(self):
        self.finish(702)
        self.start()
        self.assertFalse(self.session.avatar.get("topTask"))
        self.assertEqual(self.followed(), 0)

    def test_text_id_follow_and_finish_and_malformed_top_task_rejected(self):
        self.session.cs_Task__TryTeleport(b"fixture", "702")
        self.session.enter_space.assert_called_once_with(HERE, [12, 0, 0], 0.0)
        self.session.cs_Task__TryFinishTaskNode(b"fixture", "702", "one")
        self.assertEqual(self.session.avatar["quests"]["702"]["node"], "two")
        for bad in (None, "", [], {}, False, True, "bad", "702.0", 1.0, -702):
            with self.subTest(bad=bad):
                written = len(self.commits)
                self.select(bad)
                self.assertEqual(self.session.avatar["topTask"], 702)
                self.assertEqual(self.followed(), 702)
                self.assertEqual(len(self.commits), written)

    def test_follow_handles_null_npc_and_never_goes_to_nonfinite_or_short_positions(self):
        param = self.scripts[702]["NodeData"]["one"]["Param"]
        param["npc"] = None
        self.q.follow(702)
        self.session.enter_space.assert_called_once_with(HERE, [12, 0, 0], 0.0)
        for bad_pos in ([12, float("nan"), 0], [float("inf"), 0, 0], [12, 0], [12, True, 0]):
            with self.subTest(bad_pos=bad_pos):
                self.session.enter_space.reset_mock()
                param["position"] = bad_pos
                self.q.follow(702)
                # Not there: to the usual spot of the place.
                self.session.enter_space.assert_called_once()
                space, position, yaw = self.session.enter_space.call_args.args
                self.assertEqual(space, HERE)
                self.assertEqual(list(position), list(self.gate.SPAWN))
                self.assertTrue(all(type(v) in (int, float) and math.isfinite(v) for v in (*position, yaw)))

    def test_corrupted_non_numeric_quest_key_and_missing_script_complete_do_not_crash(self):
        saved = deepcopy(self.saved())
        saved["quests"]["bad_key"] = {"node": "one", "done": []}
        saved["questsDone"] = {"legacy_key": 1, "703": 1}
        self.reenter(saved)
        self.assertEqual(self.followed(), 702)
        self.assertEqual(self.q.props()["Task_finishedTaskRecord"], {703: {"taskID": 703}})
        self.scripts[702] = {}
        self.forget_tables()
        self.q.complete(702)
        self.assertNotIn("702", self.session.avatar["quests"])
        self.assertFalse(self.session.avatar.get("topTask"))
        self.assertEqual(self.saved()["quests"]["bad_key"], {"node": "one", "done": []})
        self.assertEqual(self.saved()["questsDone"]["legacy_key"], 1)

    def test_arrive_offers_the_choices_of_a_nearby_character(self):
        self.open()
        self.session.position = (0, 0, 0)
        self.tables["Ets2Data/NpcEtsExportData"] = {
            "desk": {"etsName": "L", "entityKey": "desk", "prefabID": "p1", "position": (0, 0, 0)},
            "far": {"etsName": "L", "entityKey": "far", "prefabID": "p2", "position": (90, 0, 0)}}
        self.forget_tables()
        self.q.prepare()
        self.q.people = {b"near": "desk", b"away": "far"}
        self.q.arrive()
        offers = [c.args[1:] for c in self.session.entity_call.call_args_list
                  if c.args[0] == "InteractAvatar.OnReciveInteractChoiceList"]
        self.assertTrue(offers)
        self.assertEqual({offer[0] for offer in offers}, {"near"})  # whoever is near, and nobody else


if __name__ == "__main__":
    unittest.main()
