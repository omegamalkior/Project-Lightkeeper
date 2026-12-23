"""Quest transitions on synthetic objectives with a disposable in-memory store."""
from copy import deepcopy
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace as Row
import unittest
from unittest.mock import Mock, patch


class QuestTransitionTests(unittest.TestCase):
    def setUp(self):
        self.graph = {
            "StartNodeID": "one", "TaskData": {},
            "NodeData": {
                "one": {"Type": "TaskTargetPos", "Param": {"idx": 7}, "Output": {"__out__": ["two"]}},
                "two": {"Type": "TaskTargetPos", "Param": {"idx": 3}, "Output": {"__out__": ["end"]}},
                "end": {"Type": "TaskFinishNode", "Param": {}},
            },
        }
        self.commits = []
        self.tables = {}
        self.store = Row(save=self.save)
        gate = Row(DB=self.store, game_table=lambda name: self.graph)
        with patch.dict(sys.modules, {"gate": gate, "combat": Row(table=lambda name: self.tables.get(name, {}))}):
            self.code = runpy.run_path(str(Path(__file__).resolve().parents[1] / "quests.py"))
        self.task = self.code["FIRST"]
        self.key = str(self.task)
        self.open({"quests": {}, "questsDone": {"other": 1}, "untouched": {"counter": 5}})

    def open(self, saved):
        self.actor = Row(avatar=deepcopy(saved), avatar_id="fixture", dungeon=False, spaceno=1,
                         log=Mock(), entity_call=Mock(), set_attr=Mock(), set_props=Mock(),
                         rewards=Row(give=Mock(), save_quest_award=self.save_quest_award))
        self.q = self.actor.quests = self.code["Quests"](self.actor)

    def save_quest_award(self, *rewards):
        self.store.save()
        def notify(end_step):
            end_step()
            self.actor.rewards.give(*rewards)
        return notify

    def save(self):
        self.commits.append(deepcopy(self.actor.avatar))

    def start(self):
        self.q.prepare()
        self.q.arrive()

    def hit(self, node):
        self.code["Handlers"].cs_Task__TryFinishTaskNode(self.actor, "fixture", self.task, node, {})

    def calls(self):
        return [call.args[0] for call in self.actor.entity_call.call_args_list]

    def reject(self, action):
        before = deepcopy(self.actor.avatar)
        prior = (self.calls(), len(self.commits), self.actor.set_attr.call_count, self.actor.set_props.call_count)
        with patch.object(self.store, "save", side_effect=OSError("fixture write failed")):
            with self.assertRaises(OSError):
                action()
        self.assertEqual((self.calls(), len(self.commits), self.actor.set_attr.call_count,
                          self.actor.set_props.call_count), prior)
        self.assertEqual(self.actor.avatar, before)

    def test_early_repeated_and_late_nodes(self):
        self.start()
        self.assertEqual(self.calls(), ["Task.AcceptTask", "Task.StartTaskNodeFromServer"])
        self.hit("two")
        self.hit("unknown")
        self.assertEqual(len(self.commits), 1)
        self.hit("one")
        self.hit("one")
        self.assertEqual(len(self.commits), 2)
        self.assertEqual(self.calls().count("Task.EndTaskNodeFromServer"), 1)
        self.assertEqual(self.commits[-1]["quests"][self.key], {"node": "two", "done": [7]})
        self.open(self.commits[-1])
        self.start()
        self.hit("one")
        self.assertEqual(self.calls(), ["Task.StartTaskNodeFromServer"])
        self.hit("two")
        self.hit("two")
        self.assertEqual(self.calls().count("Task.EndTaskNodeFromServer"), 1)
        self.open(self.commits[-1])
        self.start()
        self.hit("two")
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.actor.avatar["questsDone"], {"other": 1, self.key: 1})

    def test_failed_acceptance_is_retryable(self):
        self.reject(self.start)
        self.start()
        self.assertEqual(len(self.commits), 1)
        self.assertEqual(self.calls().count("Task.AcceptTask"), 1)

    def test_failed_advance_preserves_history_and_count(self):
        self.graph["NodeData"]["one"]["Output"]["__out__"] = ["delay"]
        self.graph["NodeData"]["delay"] = {
            "Type": "TaskDelay", "Param": {"idx": 8}, "Output": {"__out__": ["two"]}}
        self.start()
        self.q.active()[self.key]["count"] = 2
        self.reject(lambda: self.hit("one"))
        self.hit("one")
        self.assertEqual(self.commits[-1]["quests"][self.key], {"node": "two", "done": [7, 8]})

    def test_failed_finish_has_no_early_handoff(self):
        self.graph["NodeData"]["two"]["Param"]["reward"] = ["fixture"]
        self.start()
        self.hit("one")
        self.reject(lambda: self.hit("two"))
        self.actor.rewards.give.assert_not_called()
        self.hit("two")
        self.hit("two")
        self.actor.rewards.give.assert_called_once_with("fixture")
        self.assertNotIn("topTask", self.commits[-1])
        self.assertEqual(self.commits[-1]["untouched"], {"counter": 5})

    def test_failed_transition_keeps_the_departure_step(self):
        node = self.graph["NodeData"]["one"]
        node["Type"] = "TaskTeleport"
        node["Param"].update(guideTargetSpaceNo=9, position=[0, 0, 0])
        self.actor.enter_space = Mock()
        self.q.prepare()
        self.reject(lambda: self.q.travel(self.task, node))
        self.actor.enter_space.assert_not_called()
        self.q.travel(self.task, node)
        self.actor.enter_space.assert_called_once()
        self.assertEqual(self.commits[-1]["quests"][self.key], {"node": "two", "done": [7]})

    def test_reopen_first_commit_of_last_step(self):
        self.start()
        self.hit("one")
        boundary = len(self.commits)
        self.hit("two")
        # An interruption may leave only the first durable write available.
        self.open(self.commits[boundary])
        self.start()
        self.hit("two")
        self.assertEqual(self.actor.avatar["quests"], {})
        self.assertEqual(self.actor.avatar["questsDone"][self.key], 1)
        self.assertEqual(self.calls(), [])
        self.assertEqual(len(self.commits), boundary + 1)

    def test_failed_listen_event_rolls_back_count_and_retries_once(self):
        self.graph["NodeData"]["one"] = {
            "Type": "TaskTargetListen", "Param": {"idx": 7, "targetID": 99}, "Output": {"__out__": ["two"]}}
        self.tables["TargetListenData"] = {
            "99": {"listenEvent": "ChangeEquip", "condition": {"itemID": 555}, "targetValue": 2}}
        self.start()
        self.reject(lambda: self.q.event("ChangeEquip", itemID=555))
        self.assertNotIn("count", self.actor.avatar["quests"][self.key])
        self.q.event("ChangeEquip", itemID=555)
        self.assertEqual(self.commits[-1]["quests"][self.key]["count"], 1)
        self.assertEqual(self.calls().count("Task.UpdateTaskNodeFromServer"), 1)
        self.reject(lambda: self.q.event("ChangeEquip", itemID=555))
        self.assertEqual(self.actor.avatar["quests"][self.key]["count"], 1)
        self.q.event("ChangeEquip", itemID=555)
        self.assertEqual(self.commits[-1]["quests"][self.key]["count"], 2)
        self.assertEqual(self.q.custom(self.task), {"targetProcess": {99: 2}, "waitHud": 1})

    def test_malformed_or_retired_rows_ignored_by_event_and_finish(self):
        self.graph["NodeData"]["one"] = {
            "Type": "TaskTargetListen", "Param": {"idx": 7, "targetID": 99}, "Output": {"__out__": ["two"]}}
        self.tables["TargetListenData"] = {
            "99": {"listenEvent": "ChangeEquip", "condition": {"itemID": 555}, "targetValue": 1}}
        for bad in ({"node": "retired", "done": []}, {"node": "one"}, {"done": []}, None):
            with self.subTest(bad=bad):
                self.commits.clear()
                self.open({"quests": {"99999": deepcopy(bad)}, "questsDone": {}})
                self.q.take(self.task)
                self.q.arrive()
                before_bad = deepcopy(self.actor.avatar["quests"]["99999"])
                commits_before = len(self.commits)
                self.code["Handlers"].cs_Task__TryFinishTaskNode(self.actor, "fixture", 99999, "retired", {})
                self.q.finish(99999, "retired")
                self.assertEqual(len(self.commits), commits_before)
                self.q.event("ChangeEquip", itemID=555)
                self.assertEqual(self.actor.avatar["quests"]["99999"], before_bad)
                self.assertEqual(self.commits[-1]["quests"][self.key]["count"], 1)

    def test_failed_top_task_selection_rolls_back(self):
        self.start()
        self.q.accept(self.task + 1)
        self.assertEqual(self.actor.avatar["topTask"], self.task)
        self.reject(lambda: self.code["Handlers"].cs_Task__SetTopTask(self.actor, "fixture", self.task + 1))
        self.assertEqual(self.actor.avatar["topTask"], self.task)
        self.actor.avatar.pop("topTask")
        self.reject(lambda: self.code["Handlers"].cs_Task__SetTopTask(self.actor, "fixture", self.task))
        self.assertNotIn("topTask", self.actor.avatar)
        self.code["Handlers"].cs_Task__SetTopTask(self.actor, "fixture", self.task + 1)
        self.assertEqual(self.commits[-1]["topTask"], self.task + 1)
        self.actor.set_props.assert_called_with("fixture", {"Task_topTask": self.task + 1})


if __name__ == "__main__":
    unittest.main()
