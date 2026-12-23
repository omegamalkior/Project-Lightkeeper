"""Synthetic dialogue transitions using an in-memory checkpoint and inert UI. -A"""
from copy import deepcopy
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace as Row
import unittest
from unittest.mock import Mock, patch


def conversation(label, speaker, following):
    return {"Type": "TaskTalk", "Param": {"npc": {"entity": [speaker]}, "dialogID": label},
            "Output": {"__out__": [following]}}


class DialogueChoices(unittest.TestCase):
    def setUp(self):
        self.graphs = {}
        self.writes = []
        self.pages = []
        self.refuse = None
        store = Row(save=lambda: self.writes.append(deepcopy(self.actor.avatar)))
        gate = Row(DB=store, game_table=self.graphs.get)
        with patch.dict(sys.modules, {"gate": gate, "combat": Row(table=lambda _: {})}):
            self.code = runpy.run_path(str(Path(__file__).resolve().parents[1] / "quests.py"))
        self.handlers = self.code["Handlers"]
        self.restore({"quests": {}, "unchanged": {"key": "keep"}})
        self.add(1, "A", "left")

    def restore(self, checkpoint):
        self.actor = Row(avatar=deepcopy(checkpoint), avatar_id="fixture", log=Mock(),
                         set_attr=self.display, entity_call=Mock(), set_props=Mock())
        self.q = self.actor.quests = self.code["Quests"](self.actor)
        self.q.people = {b"left": "left", b"right": "right"}

    def add(self, quest, label, speaker):
        self.graphs[f"taskData_{quest}"] = {"NodeData": {
            "one": conversation(label, speaker, "two"),
            "two": conversation("B", speaker, "stop"),
            "stop": {"Type": "TaskTargetPos", "Param": {}},
        }}
        self.q.active()[str(quest)] = {"node": "one", "done": []}

    def display(self, _, key, value):
        if key[0] != "Dialog_dialogData":
            return
        event = "close" if value is None else "open"
        if self.refuse == event:
            raise OSError("fixture refused the update")
        self.pages.append((key[1], None if value is None else
                           (value["taskID"], value["taskNodeID"], value["entityID"])))

    def choose(self, label="A", speaker=b"left"):
        self.handlers.cs_Dialog__PlayDialog(self.actor, speaker, label)

    def end(self, label="A", skipped=False):
        self.handlers.cs_Dialog__FinishDialog(self.actor, b"fixture", label, skipped)

    def state(self, *nodes, writes):
        self.assertEqual({k: v["node"] for k, v in self.q.active().items()},
                         {str(i): node for i, node in enumerate(nodes, 1)})
        self.assertEqual(len(self.writes), writes)
        self.assertEqual(self.actor.avatar["unchanged"], {"key": "keep"})

    def test_normal(self):
        self.choose()
        self.state("one", writes=0)
        self.end()
        self.state("two", writes=1)
        self.assertEqual(self.pages, [("A", (1, "one", "left")), ("A", None)])

    def test_skip_confirms_only_once(self):
        self.choose()
        self.end(skipped=True)
        self.end()
        self.state("two", writes=1)
        self.assertEqual(len(self.pages), 2)

    def test_repeated_open_and_close(self):
        self.choose()
        self.choose()
        self.end()
        self.end()
        self.choose()
        self.state("two", writes=1)
        self.assertEqual(len(self.pages), 2)

    def test_wrong_label_or_speaker_and_unopened_completion(self):
        self.choose("B")
        self.choose(speaker=b"right")
        self.end(skipped=True)
        self.state("one", writes=0)
        self.assertEqual(self.pages, [])

    def test_same_label_different_speakers(self):
        self.add(2, "A", "right")
        self.choose(speaker=b"right")
        self.choose()
        self.end(skipped=True)
        self.state("one", "two", writes=1)
        self.assertEqual(self.pages, [("A", (2, "one", "right")), ("A", None)])

    def test_same_label_same_speaker_matches_the_published_choice(self):
        self.add(2, "A", "left")
        self.choose()
        chosen = self.pages[0][1][0]
        self.end()
        self.assertEqual([k for k, v in self.q.active().items() if v["node"] == "two"],
                         [str(chosen)])
        self.assertEqual(len(self.writes), 1)

    def test_late_close_does_not_confirm_another_node(self):
        self.graphs["taskData_1"]["NodeData"]["two"]["Param"]["dialogID"] = "A"
        self.choose()
        self.q.active()["1"]["node"] = "two"
        self.end()
        self.state("two", writes=0)
        self.choose()
        self.end()
        self.state("stop", writes=1)

    def test_unfinished_choice_must_be_reopened_after_restore(self):
        self.choose()
        self.restore(self.actor.avatar)
        self.end(skipped=True)
        self.state("one", writes=0)
        self.choose()
        self.end()
        self.state("two", writes=1)

    def test_restored_next_choice_ignores_previous_completion(self):
        self.choose()
        self.end()
        self.restore(self.writes[-1])
        self.end()
        self.choose()
        self.state("two", writes=1)
        self.assertEqual([c["id"] for c in self.q.choices(b"left")], ["B"])
        self.choose("B")
        self.end("B")
        self.state("stop", writes=2)

    def test_refused_open_never_authorizes_completion(self):
        self.refuse = "open"
        with self.assertRaises(OSError):
            self.choose()
        self.refuse = None
        self.end()
        self.state("one", writes=0)
        self.assertEqual(self.pages, [])
        self.choose()
        self.end()
        self.state("two", writes=1)

    def test_refused_close_can_be_retried(self):
        self.choose()
        self.refuse = "close"
        with self.assertRaises(OSError):
            self.end()
        self.state("one", writes=0)
        self.refuse = None
        self.end()
        self.end()
        self.state("two", writes=1)
        self.assertEqual(len(self.pages), 2)

    def test_doubles_keeps_ambient_npc_for_retired_node_and_dungeon(self):
        """Retired quest rows and dungeons must not suppress ambient NPCs without replacement. -G"""
        self.graphs["taskData_1"]["NodeData"]["one"]["Param"]["guideTargetSpaceNo"] = 1001
        self.actor.spaceno = 100101
        self.actor.dungeon = False
        chars = {"left": {"entityKey": "left", "prefabID": "P_LEFT", "position": [0.0, 0.0, 0.0]}}
        with patch.dict(self.q.doubles.__globals__, {"characters": lambda: chars}):
            self.assertEqual(self.q.doubles(), {"P_LEFT"})
            # Retired node: arrive() skips quest spawn, so doubles() must not suppress ambient copy.
            self.q.active()["1"]["node"] = "retired_node"
            self.assertEqual(self.q.doubles(), set())
            # Malformed row: same protection.
            self.q.active()["1"] = {"node": "one"}
            self.assertEqual(self.q.doubles(), set())
            # Dungeon: arrive() returns early, so doubles() must not suppress ambient copy.
            self.q.active()["1"] = {"node": "one", "done": []}
            self.actor.dungeon = 601901
            self.assertEqual(self.q.doubles(), set())

    def test_choices_guards_unknown_entity_and_malformed_talk_node(self):
        """Unknown/ambient entities and partial TaskTalk params must not raise KeyError or match ''. -G"""
        self.graphs["taskData_1"]["NodeData"]["one"] = {"Type": "TaskTalk", "Param": {}, "Output": {"__out__": ["two"]}}
        self.assertEqual(self.q.choices(b"ambient_vendor"), [])
        self.assertEqual(self.q.choices(b"left"), [])
        self.graphs["taskData_1"]["NodeData"]["one"] = {
            "Type": "TaskTalk", "Param": {"npc": {"entity": [""]}, "dialogID": "A"}, "Output": {"__out__": ["two"]}}
        self.assertEqual(self.q.choices(b"ambient_vendor"), [])
        self.assertEqual(self.q.choices(b"left"), [])

    def test_repeated_open_short_circuits_and_offer_caches_characters(self):
        """Already-open dialog skips choice scan; offer looks up characters once. -G"""
        self.choose()
        with patch.object(self.q, "choices", side_effect=AssertionError("should not rescan")):
            self.choose()
        calls = 0
        def fake_chars():
            nonlocal calls
            calls += 1
            return {"left": {"entityKey": "left", "position": [0.0, 0.0, 0.0]},
                    "right": {"entityKey": "right", "position": [1.0, 0.0, 0.0]}}
        self.actor.position = [0.0, 0.0, 0.0]
        with patch.dict(self.q.offer.__globals__, {"characters": fake_chars}):
            self.q.offer()
            self.assertEqual(calls, 1)
            self.q.people = {}
            self.q.offer()
            self.assertEqual(calls, 1)


if __name__ == "__main__":
    unittest.main()
