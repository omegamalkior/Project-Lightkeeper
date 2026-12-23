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

    def test_cross_map_travel_to_finish_node_completes_atomically(self):
        self.graph["NodeData"]["one"] = {
            "Type": "TaskTeleport",
            "Param": {"idx": 7, "guideTargetSpaceNo": 9, "position": [1, 2, 3]},
            "Output": {"__out__": ["end"]},
        }
        self.actor.enter_space = Mock()
        self.q.prepare()
        self.q.travel(self.task, self.graph["NodeData"]["one"])
        self.actor.enter_space.assert_called_once_with(901, [1, 2, 3], 0.0)
        self.assertNotIn(self.key, self.commits[-1]["quests"])
        self.assertEqual(self.commits[-1]["questsDone"][self.key], 1)

    def test_completion_clears_told_preserves_active_post_task_and_missing_script(self):
        other_key = str(self.task + 1)
        self.graph["TaskData"]["postTask"] = [self.task + 1]
        self.start()
        self.q.active()[other_key] = {"node": "two", "done": [7]}
        self.hit("one")
        self.hit("two")
        # postTask must never reset an already-active quest back to StartNodeID.
        self.assertEqual(self.q.active()[other_key], {"node": "two", "done": [7]})
        # Re-accepting a completed quest when no topTask is set must announce topTask again.
        self.actor.avatar.pop("topTask", None)
        self.actor.set_props.reset_mock()
        self.q.accept(self.task)
        self.actor.set_props.assert_any_call("fixture", {"Task_topTask": self.task})
        # complete() when a script definition is unavailable must not crash.
        with patch.dict(self.code, {"script": lambda quest: None}):
            self.q.complete(self.task)
        self.assertNotIn(self.key, self.q.active())

    def test_offer_skips_when_position_unset(self):
        self.tables["Ets2Data/NpcEtsExportData"] = {
            "1": {"entityKey": "speaker", "prefabID": "p1", "position": [0.0, 0.0, 0.0]}}
        self.actor.position = None
        self.q.people = {b"npc": "speaker"}
        self.q.offer()
        self.assertEqual(self.calls(), [])

    def test_non_numeric_quest_keys_and_bool_top_task_handled_safely(self):
        self.open({"quests": {"bad": {"node": "one", "done": []}}, "questsDone": {"other": 1}})
        self.assertEqual(self.q.props()["Task_finishedTaskRecord"], {})
        self.assertFalse(self.q.can_guide("bad"))
        self.assertFalse(self.q.can_guide(True))
        self.q.arrive()
        self.assertEqual(self.q.doubles(), set())
        self.assertEqual(self.q.choices(b"npc"), [])
        self.q.event("ChangeEquip", itemID=1)
        for bad_top in (False, True, "bad", None):
            self.code["Handlers"].cs_Task__SetTopTask(self.actor, "fixture", bad_top)
        self.assertNotIn("topTask", self.actor.avatar)
        self.assertEqual(len(self.commits), 0)

    def test_prepare_clears_dangling_dialogues_for_reopen(self):
        self.graph["NodeData"]["one"] = {
            "Type": "TaskTalk",
            "Param": {"idx": 7, "npc": {"entity": ["speaker"]}, "dialogID": "D1"},
            "Output": {"__out__": ["two"]},
        }
        self.q.take(self.task)
        self.q.people = {b"npc": "speaker"}
        self.q.talk("D1", b"npc")
        self.assertIn("D1", self.q.talks)
        # Map travel runs prepare() and drops old space entities.
        self.q.prepare()
        self.assertNotIn("D1", self.q.talks)
        self.actor.set_attr.assert_any_call("fixture", ["Dialog_dialogData", "D1"], None)
        self.q.people = {b"npc2": "speaker"}
        self.q.talk("D1", b"npc2")
        self.assertIn("D1", self.q.talks)

    def test_cyclic_silent_steps_roll_back_without_hanging(self):
        self.graph["NodeData"]["one"]["Output"]["__out__"] = ["loop_a"]
        self.graph["NodeData"]["loop_a"] = {
            "Type": "TaskDelay", "Param": {"idx": 8}, "Output": {"__out__": ["loop_b"]}}
        self.graph["NodeData"]["loop_b"] = {
            "Type": "TaskActivate", "Param": {"idx": 9}, "Output": {"__out__": ["loop_a"]}}
        self.start()
        before = deepcopy(self.actor.avatar)
        commits_before = len(self.commits)
        with self.assertRaises(ValueError):
            self.hit("one")
        self.assertEqual(self.actor.avatar, before)
        self.assertEqual(len(self.commits), commits_before)


    def test_duplicate_complete_is_noop_and_preserves_follow_up_progress(self):
        follow = self.task + 1
        self.graph["TaskData"]["postTask"] = [follow]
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
        self.assertNotIn(self.key, self.actor.avatar["quests"])
        self.assertEqual(self.actor.avatar["questsDone"][self.key], 1)

    def test_completion_post_task_never_overwrites_active_or_completed_quest(self):
        second, third, follow = self.task + 1, self.task + 2, self.task + 3
        self.graph["TaskData"]["postTask"] = [follow]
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
        self.assertEqual(self.actor.avatar["quests"][str(follow)], {"node": "two", "done": [7]})
        self.graph["TaskData"]["postTask"] = []
        self.q.finish(follow, "two")
        self.assertNotIn(str(follow), self.actor.avatar["quests"])
        self.assertEqual(self.actor.avatar["questsDone"][str(follow)], 1)
        self.graph["TaskData"]["postTask"] = [follow]
        self.q.finish(third, "one")
        self.q.finish(third, "two")
        self.assertNotIn(str(follow), self.actor.avatar["quests"])
        self.assertEqual(self.actor.avatar["questsDone"][str(follow)], 1)


if __name__ == "__main__":
    unittest.main()
