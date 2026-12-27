"""Quest transitions on synthetic objectives: the real quest engine, a real session without a wire, a disposable store."""
from copy import deepcopy
import unittest
from unittest.mock import Mock

from _quest_fixture import OLD, QuestCase, plain


class QuestTransitionTests(QuestCase):
    def listen(self, wanted=2):
        """The first step waits for something that the server tells the quests about."""
        self.graph["NodeData"]["one"] = {
            "Type": "TaskTargetListen", "Param": {"idx": 7, "targetID": 99}, "Output": {"__out__": ["two"]}}
        self.tables["TargetListenData"] = {
            "99": {"listenEvent": "ChangeEquip", "condition": {"itemID": 555}, "targetValue": wanted}}
        self.forget_tables()

    def follow_up(self, *quests):
        """The player gets these quests by himself once the fixture's quest is over."""
        self.graph["TaskData"]["postTask"] = list(quests)
        for quest in quests:
            self.scripts.setdefault(quest, plain())["TaskData"]["autoGet"] = 1

    def test_early_repeated_and_late_nodes(self):
        self.start()
        self.assertEqual(self.calls(), ["Task.OnTopTaskChange", "Task.AcceptTask", "Task.StartTaskNodeFromServer"])
        written = len(self.commits)
        self.hit("two")
        self.hit("unknown")
        self.assertEqual(len(self.commits), written)  # not his step yet: nothing happens
        self.assertEqual(self.calls().count("Task.EndTaskNodeFromServer"), 0)
        self.hit("one")
        self.hit("one")
        self.assertEqual(self.calls().count("Task.EndTaskNodeFromServer"), 1)
        self.assertEqual(self.saved()["quests"][self.key], {"node": "two", "done": [7]})
        self.open()
        self.start()
        self.hit("one")
        self.assertEqual(self.calls(), ["Task.StartTaskNodeFromServer"])
        self.assertEqual(self.actor.entity_call.call_args.args[1:3], (self.task, "two"))
        self.hit("two")
        self.hit("two")
        self.assertEqual(self.calls().count("Task.EndTaskNodeFromServer"), 1)
        self.assertEqual(self.calls().count("Task.TaskSuccess"), 1)
        self.open()
        self.start()
        self.hit("two")
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.saved()["questsDone"], {str(OLD): 1, self.key: 1})
        self.assertEqual(self.saved()["quests"], {})

    def test_failed_acceptance_is_retryable(self):
        self.reject(self.start)
        self.assertEqual(self.saved()["quests"], {})
        self.start()
        self.assertEqual(self.saved()["quests"][self.key], {"node": "one", "done": []})
        self.assertEqual(self.calls().count("Task.AcceptTask"), 1)

    def test_failed_advance_preserves_history_and_count(self):
        self.graph["NodeData"]["one"]["Output"]["__out__"] = ["delay"]
        self.graph["NodeData"]["delay"] = {
            "Type": "TaskDelay", "Param": {"idx": 8}, "Output": {"__out__": ["two"]}}
        self.start()
        self.q.active()[self.key]["count"] = 2
        self.reject(lambda: self.hit("one"))
        self.assertEqual(self.saved()["quests"][self.key], {"node": "one", "done": [], "count": 2})
        self.hit("one")
        self.assertEqual(self.saved()["quests"][self.key], {"node": "two", "done": [7, 8]})
        self.assertEqual(self.calls().count("Task.EndTaskNodeFromServer"), 1)

    def test_failed_finish_is_not_kept_and_pays_once_when_it_works(self):
        give = self.actor.rewards.give = Mock()
        self.graph["NodeData"]["two"]["Param"]["reward"] = ["fixture"]
        self.start()
        self.hit("one")
        self.reject(lambda: self.hit("two"))
        # Not saved: he is still at the step, and nothing says that it is over.
        self.assertEqual(self.saved()["quests"][self.key], {"node": "two", "done": [7]})
        self.assertNotIn(self.key, self.saved()["questsDone"])
        give.reset_mock()
        self.hit("two")
        self.hit("two")
        give.assert_called_once_with("fixture")
        saved = self.saved()
        self.assertEqual((saved["quests"], saved["questsDone"][self.key]), ({}, 1))
        self.assertFalse(saved.get("topTask"))
        self.assertEqual(saved["untouched"], {"counter": 5})

    def test_failed_transition_keeps_the_departure_step(self):
        node = self.graph["NodeData"]["one"]
        node["Type"] = "TaskTeleport"
        node["Param"].update(guideTargetSpaceNo=9, position=[0, 0, 0])
        self.actor.enter_space = Mock()
        self.q.prepare()
        self.reject(lambda: self.q.travel(self.task, node))
        self.actor.enter_space.assert_not_called()
        self.assertEqual(self.saved()["quests"][self.key], {"node": "one", "done": []})
        self.q.travel(self.task, node)
        self.actor.enter_space.assert_called_once()
        self.assertEqual(self.actor.enter_space.call_args.args[0], 9)
        self.assertEqual(self.saved()["quests"][self.key], {"node": "two", "done": [7]})

    def test_reopen_between_the_last_step_and_the_end(self):
        self.start()
        self.hit("one")
        boundary = len(self.commits)
        self.hit("two")
        # The server may stop between the two writes of the last step: the step is left, the quest is not over yet.
        self.assertEqual(self.commits[boundary]["quests"][self.key], {"node": "end", "done": [7, 3]})
        self.open(self.commits[boundary])
        self.start()
        self.hit("two")
        self.assertEqual(self.actor.avatar["quests"], {})
        self.assertEqual(self.saved()["questsDone"][self.key], 1)
        self.assertEqual(self.calls().count("Task.TaskSuccess"), 1)
        self.assertNotIn("Task.StartTaskNodeFromServer", self.calls())

    def test_failed_listen_event_rolls_back_count_and_retries_once(self):
        self.listen()
        self.start()
        self.reject(lambda: self.q.event("ChangeEquip", itemID=555))
        self.assertNotIn("count", self.actor.avatar["quests"][self.key])
        self.q.event("ChangeEquip", itemID=555)
        self.assertEqual(self.saved()["quests"][self.key]["count"], 1)
        self.assertEqual(self.calls().count("Task.UpdateTaskNodeFromServer"), 1)
        self.reject(lambda: self.q.event("ChangeEquip", itemID=555))
        self.assertEqual(self.actor.avatar["quests"][self.key]["count"], 1)
        self.q.event("ChangeEquip", itemID=555)
        self.assertEqual(self.saved()["quests"][self.key]["count"], 2)
        self.assertEqual(self.q.custom(self.task), {"targetProcess": {99: 2}, "waitHud": 1})

    def test_malformed_or_retired_rows_ignored_by_event_and_finish(self):
        self.listen(1)
        for bad in ({"node": "retired", "done": []}, {"node": "one"}, {"done": []}, None):
            with self.subTest(bad=bad):
                self.commits.clear()
                self.open({"quests": {"99999": deepcopy(bad)}, "questsDone": {}})
                self.q.take(self.task)
                self.q.arrive()
                before_bad = deepcopy(self.actor.avatar["quests"]["99999"])
                commits_before = len(self.commits)
                self.hit("retired", 99999)
                self.q.finish(99999, "retired")
                self.assertEqual(len(self.commits), commits_before)
                self.q.event("ChangeEquip", itemID=555)
                self.assertEqual(self.actor.avatar["quests"]["99999"], before_bad)
                self.assertEqual(self.saved()["quests"][self.key]["count"], 1)

    def test_failed_top_task_selection_rolls_back(self):
        self.start()
        self.q.accept(self.task + 1)
        self.assertEqual(self.actor.avatar["topTask"], self.task)
        self.reject(lambda: self.actor.cs_Task__SetTopTask(b"fixture", self.task + 1))
        self.assertEqual(self.actor.avatar["topTask"], self.task)
        self.actor.avatar.pop("topTask")
        self.reject(lambda: self.actor.cs_Task__SetTopTask(b"fixture", self.task))
        self.assertNotIn("topTask", self.actor.avatar)
        self.actor.cs_Task__SetTopTask(b"fixture", self.task + 1)
        self.assertEqual(self.saved()["topTask"], self.task + 1)
        self.actor.set_props.assert_called_with(b"fixture", {"Task_topTask": self.task + 1})

    def test_cross_map_travel_to_finish_node_completes_on_arrival(self):
        self.graph["NodeData"]["one"] = {
            "Type": "TaskTeleport",
            "Param": {"idx": 7, "guideTargetSpaceNo": 9, "position": [1, 2, 3]},
            "Output": {"__out__": ["end"]},
        }
        self.actor.enter_space = Mock()
        self.q.prepare()
        self.q.travel(self.task, self.graph["NodeData"]["one"])
        self.actor.enter_space.assert_called_once_with(9, [1, 2, 3], 0.0)
        # The journey and the step are one write. He is not there yet: the end comes with the arrival, also after a restart.
        self.assertEqual(self.saved()["quests"][self.key], {"node": "end", "done": [7]})
        self.open()
        self.actor.spaceno = 9
        self.start()
        self.assertNotIn(self.key, self.saved()["quests"])
        self.assertEqual(self.saved()["questsDone"][self.key], 1)
        self.assertEqual(self.calls(), ["Task.TaskSuccess"])

    def test_completion_preserves_active_post_task_and_missing_script(self):
        other = self.task + 1
        self.follow_up(other)
        self.start()
        self.q.active()[str(other)] = {"node": "two", "done": [7]}
        self.hit("one")
        self.hit("two")
        self.assertIn(self.key, self.saved()["questsDone"])
        # postTask must never reset an already-active quest back to StartNodeID.
        self.assertEqual(self.saved()["quests"][str(other)], {"node": "two", "done": [7]})
        # Accepting a quest while none is followed must announce the followed one again.
        self.actor.avatar.pop("topTask", None)
        self.actor.set_props.reset_mock()
        self.q.accept(self.task)
        self.actor.set_props.assert_any_call(b"fixture", {"Task_topTask": self.task})
        # complete() when a script definition is unavailable must not crash.
        self.scripts[self.task] = {}
        self.forget_tables()
        self.q.complete(self.task)
        self.assertNotIn(self.key, self.q.active())
        self.assertNotIn(self.key, self.saved()["quests"])

    def test_non_numeric_quest_keys_and_bool_top_task_handled_safely(self):
        self.open({"quests": {"bad": {"node": "one", "done": []}}, "questsDone": {"other": 1}})
        self.assertEqual(self.q.props()["Task_finishedTaskRecord"], {})
        self.assertFalse(self.q.can_guide("bad"))
        self.assertFalse(self.q.can_guide(True))
        self.start()
        self.assertEqual(self.q.choices(b"npc"), [])
        self.q.event("ChangeEquip", itemID=1)
        written = len(self.commits)
        for bad_top in (False, True, "bad", None, self.task + 5):
            self.actor.cs_Task__SetTopTask(b"fixture", bad_top)
        for bad in ("bad", True, None, [], 1.5):
            self.hit("one", bad)
            self.actor.cs_Task__PassTask(b"fixture", bad)
            self.actor.cs_Task__TryTeleport(b"fixture", bad)
        self.assertEqual(len(self.commits), written)
        self.assertEqual(self.actor.avatar["quests"]["bad"], {"node": "one", "done": []})
        self.assertEqual(self.actor.avatar["questsDone"]["other"], 1)

    def test_arrival_clears_dangling_dialogues_for_reopen(self):
        self.graph["NodeData"]["one"] = {
            "Type": "TaskTalk",
            "Param": {"idx": 7, "npc": {"name": "L", "entity": ["speaker"]}, "dialogID": "D1"},
            "Output": {"__out__": ["two"]},
        }
        self.tables["Ets2Data/NpcEtsExportData"] = {
            "L_speaker": {"etsName": "L", "entityKey": "speaker", "prefabID": "p1", "position": [0.0, 0.0, 0.0]}}
        self.forget_tables()
        self.q.take(self.task)
        self.q.people = {b"npc": "L_speaker"}
        self.actor.cs_Dialog__PlayDialog(b"npc", "D1")
        self.assertIn("D1", self.q.talks)
        # He travels away in the middle of it: the place is made anew, and the conversation can begin again.
        self.q.prepare()
        self.q.arrive()
        self.assertNotIn("D1", self.q.talks)
        self.actor.set_attr.assert_any_call(b"fixture", ["Dialog_dialogData", "D1"], None)
        self.q.people = {b"npc2": "L_speaker"}
        self.actor.cs_Dialog__PlayDialog(b"npc2", "D1")
        self.assertIn("D1", self.q.talks)
        self.actor.cs_Dialog__FinishDialog(b"npc2", "D1")
        self.assertEqual(self.saved()["quests"][self.key], {"node": "two", "done": [7]})

    def test_cyclic_silent_steps_stop_without_hanging(self):
        self.graph["NodeData"]["one"]["Output"]["__out__"] = ["loop_a"]
        self.graph["NodeData"]["loop_a"] = {
            "Type": "TaskDelay", "Param": {"idx": 8}, "Output": {"__out__": ["loop_b"]}}
        self.graph["NodeData"]["loop_b"] = {
            "Type": "TaskActivate", "Param": {"idx": 9}, "Output": {"__out__": ["loop_a"]}}
        self.start()
        self.hit("one")
        self.assertTrue(any("circle" in line for line in self.logged), self.logged)
        saved = self.saved()["quests"][self.key]
        self.assertIn(saved["node"], ("loop_a", "loop_b"))
        self.assertEqual(saved, self.actor.avatar["quests"][self.key])
        self.assertLessEqual(len(saved["done"]), 4)  # once around, not for ever
        self.assertEqual(self.calls().count("Task.EndTaskNodeFromServer"), 1)

    def test_duplicate_complete_is_noop_and_preserves_follow_up_progress(self):
        follow = self.task + 1
        self.follow_up(follow)
        self.start()
        self.q.complete(self.task)
        self.assertEqual(self.actor.avatar["quests"][str(follow)], {"node": "one", "done": []})
        self.q.finish(follow, "one")
        self.assertEqual(self.actor.avatar["quests"][str(follow)], {"node": "two", "done": [7]})
        commits_before = len(self.commits)
        self.actor.set_attr.reset_mock()
        self.actor.entity_call.reset_mock()
        self.q.complete(self.task)
        self.assertEqual(len(self.commits), commits_before)
        self.actor.set_attr.assert_not_called()
        self.actor.entity_call.assert_not_called()
        self.assertEqual(self.actor.avatar["quests"][str(follow)], {"node": "two", "done": [7]})
        # Explicitly re-accepting a repeatable quest still allows a new active run to complete.
        self.graph["TaskData"]["postTask"] = []
        self.q.accept(self.task)
        self.q.complete(self.task)
        self.assertNotIn(self.key, self.saved()["quests"])
        self.assertEqual(self.saved()["questsDone"][self.key], 1)

    def test_completion_post_task_never_overwrites_active_or_completed_quest(self):
        second, third, follow = self.task + 1, self.task + 2, self.task + 3
        for other in (second, third, follow):
            self.scripts[other] = plain()
        self.follow_up(follow)
        self.scripts[second]["TaskData"]["postTask"] = self.scripts[third]["TaskData"]["postTask"] = [follow]
        self.start()
        self.q.accept(second)
        self.q.accept(third)
        self.hit("one")
        self.hit("two")
        self.assertEqual(self.actor.avatar["quests"][str(follow)], {"node": "one", "done": []})
        self.q.finish(follow, "one")
        self.assertEqual(self.actor.avatar["quests"][str(follow)], {"node": "two", "done": [7]})
        self.q.finish(second, "one")
        self.q.finish(second, "two")
        self.assertIn(str(second), self.actor.avatar["questsDone"])
        self.assertEqual(self.actor.avatar["quests"][str(follow)], {"node": "two", "done": [7]})
        self.q.finish(follow, "two")
        self.assertNotIn(str(follow), self.actor.avatar["quests"])
        self.assertEqual(self.actor.avatar["questsDone"][str(follow)], 1)
        self.q.finish(third, "one")
        self.q.finish(third, "two")
        self.assertIn(str(third), self.actor.avatar["questsDone"])
        self.assertNotIn(str(follow), self.actor.avatar["quests"])
        self.assertEqual(self.saved()["questsDone"][str(follow)], 1)


if __name__ == "__main__":
    unittest.main()
