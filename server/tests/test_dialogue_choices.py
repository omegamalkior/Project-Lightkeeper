"""Synthetic dialogue transitions: the real quest engine on a real session (no transport) and a real store in a temporary folder. -A"""
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from _session_fixture import make_session, serve_tables, use_loop, use_server

HAVEN = 100101
ROOM, STAGE = "room", "stage"  # level scripts: where the two characters always stand, and another spot of the first one


def conversation(label, speaker, following):
    return {"Type": "TaskTalk", "Param": {"npc": {"name": ROOM, "entity": [speaker]}, "dialogID": label},
            "Output": {"__out__": [following]}}


def character(script, entity):
    return {"prefabID": f"P_{entity.upper()}", "etsName": script, "entityKey": entity, "position": [0.0, 0.0, 0.0]}


class DialogueChoices(unittest.TestCase):
    def setUp(self):
        self.gate = use_server(self)
        import quests
        self.quests = quests
        self.graphs = serve_tables(self, self.gate, {
            "SpaceData": {str(HAVEN): {"serverSpaceEvents": [ROOM]}},
            "Ets2Data/NpcEtsExportData": {f"{script}_{entity}": character(script, entity)
                                          for script, entity in ((ROOM, "left"), (ROOM, "right"), (STAGE, "left"))},
        })
        use_loop(self)
        self.writes = 0
        self.pages = []
        self.refuse = None
        real_replace = os.replace

        def counted_replace(src, dst):
            real_replace(src, dst)
            if Path(dst).resolve() == self.db_path:
                self.writes += 1

        self.enterContext(patch.object(os, "replace", side_effect=counted_replace))
        saved = {"roleid": "A", "quests": {}, "unchanged": {"key": "keep"}}
        self.db_path.write_text(json.dumps({"avatars": {"A": saved}}), encoding="utf-8")
        self.restore()
        self.add(1, "A", "left")

    def restore(self):
        """A new session on what is saved: the player stands in Haven, next to both characters."""
        self.gate.DB = self.gate.GateDb(str(self.db_path))
        self.actor = make_session(self.gate, self.gate.DB.avatars()["A"])
        self.actor.filled = self.actor.space_id  # he has arrived: the client gets the steps
        self.actor.settled, self.actor.position = True, (0.0, 0.0, 0.0)
        self.actor.set_attr = self.display
        self.q = self.actor.quests
        self.q.people = {b"left": f"{ROOM}_left", b"right": f"{ROOM}_right"}
        self.writes = 0

    def add(self, quest, label, speaker):
        """The player has a quest of three steps: two conversations with the same character, and a walk."""
        self.graphs[f"taskData_{quest}"] = {"TaskData": {}, "StartNodeID": "one", "NodeData": {
            "one": conversation(label, speaker, "two"),
            "two": conversation("B", speaker, "stop"),
            "stop": {"Type": "TaskTargetPos", "Param": {}, "Output": {}},
        }}
        self.assertTrue(self.q.take(quest))
        self.q.start(quest)
        self.writes = 0

    def display(self, _, key, value):
        if key[0] != "Dialog_dialogData":
            return
        event = "close" if value is None else "open"
        if self.refuse == event:
            raise OSError("fixture refused the update")
        self.pages.append((key[1], None if value is None else
                           (value["taskID"], value["taskNodeID"], value["entityID"])))

    def choose(self, label="A", speaker=b"left"):
        self.actor.cs_Dialog__PlayDialog(speaker, label)

    def end(self, label="A", skipped=False):
        self.actor.cs_Dialog__FinishDialog(b"fixture", label, skipped)

    def on_disk(self):
        return json.loads(self.db_path.read_text(encoding="utf-8"))["avatars"]["A"]

    def state(self, *nodes, writes):
        expected = {str(i): node for i, node in enumerate(nodes, 1)}
        self.assertEqual({k: v["node"] for k, v in self.q.active().items()}, expected)
        self.assertEqual(self.writes, writes)
        saved = self.on_disk()  # what is in the session is what is saved
        self.assertEqual({k: v["node"] for k, v in saved["quests"].items()}, expected)
        self.assertEqual(self.actor.avatar["unchanged"], {"key": "keep"})
        self.assertEqual(saved["unchanged"], {"key": "keep"})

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
        # The conversation is the one of the character who was asked, and it is there once. The engine knows a conversation
        # by its name alone: when it is over, every quest that waits for that name goes on (Quests.talked), so only the
        # quest that it was opened for is looked at here.
        self.add(2, "A", "right")
        self.choose(speaker=b"right")
        self.choose()
        self.assertEqual(self.pages, [("A", (2, "one", "right"))])
        self.end(skipped=True)
        self.assertEqual(self.q.active()["2"]["node"], "two")
        self.assertEqual(self.on_disk()["quests"]["2"]["node"], "two")
        self.assertEqual(self.pages, [("A", (2, "one", "right")), ("A", None)])

    def test_same_label_same_speaker_opens_one_conversation(self):
        # As above: one conversation for two quests that wait for the same name, and the quest it is opened for goes on.
        self.add(2, "A", "left")
        self.choose()
        self.assertEqual(len(self.pages), 1)
        chosen = self.pages[0][1][0]
        self.end()
        self.assertEqual(self.q.active()[str(chosen)]["node"], "two")
        self.assertEqual(self.on_disk()["quests"][str(chosen)]["node"], "two")
        self.assertEqual(len(self.pages), 2)

    def test_unfinished_choice_must_be_reopened_after_restore(self):
        self.choose()
        self.restore()
        self.end(skipped=True)
        self.state("one", writes=0)
        self.choose()
        self.end()
        self.state("two", writes=1)

    def test_restored_next_choice_ignores_previous_completion(self):
        self.choose()
        self.end()
        self.state("two", writes=1)
        self.restore()
        self.end()
        self.choose()
        self.state("two", writes=0)
        self.assertEqual([c["id"] for c in self.q.choices(b"left")], ["B"])
        self.choose("B")
        self.end("B")
        self.state("stop", writes=1)

    def test_refused_close_saves_nothing_and_the_conversation_can_be_had_again(self):
        self.choose()
        self.refuse = "close"
        with self.assertRaises(OSError):
            self.end()
        self.state("one", writes=0)
        self.refuse = None
        self.end()  # it is not open any more: nothing to confirm
        self.state("one", writes=0)
        self.choose()
        self.end()
        self.end()
        self.state("two", writes=1)
        self.assertEqual(self.pages, [("A", (1, "one", "left")), ("A", (1, "one", "left")), ("A", None)])

    def created(self):
        """Whom the quests have in another spot than his usual one, and whom they create there (NpcPrefab keys)."""
        cast, made = self.q.everybody(), []
        self.q.people = {}
        with patch.object(self.actor, "create_character",
                          side_effect=lambda npc, quest=False: made.append(npc["prefabID"]) or npc["prefabID"].encode()):
            self.q.show_people()
        return cast, made

    def test_everybody_keeps_ambient_npc_for_retired_node_and_dungeon(self):
        """Retired quest rows and dungeons must not take a character from his usual spot without the copy that replaces him. -G"""
        # The first step wants the left one at another spot of this place: he leaves his usual one (GateSession.show_people
        # creates him there only when everybody() does not have him elsewhere)
        self.graphs["taskData_1"]["NodeData"]["one"]["Param"].update(npc={"name": STAGE, "entity": ["left"]},
                                                                     guideTargetSpaceNo=1001)
        self.quests.places.cache_clear()
        self.assertEqual(self.created(), ({"P_LEFT": f"{STAGE}_left"}, ["P_LEFT"]))
        # Retired node: no step, so nobody is put anywhere and the usual copy stays.
        self.q.active()["1"]["node"] = "retired_node"
        self.assertEqual(self.created(), ({}, []))
        # Malformed row: same protection.
        self.q.active()["1"] = {"node": "one"}
        self.assertEqual(self.created(), ({}, []))
        # Dungeon: the quest does not go on there, so nobody of it is there.
        self.q.active()["1"] = {"node": "one", "done": []}
        self.assertEqual(self.created(), ({"P_LEFT": f"{STAGE}_left"}, ["P_LEFT"]))
        self.actor.dungeon = 601901
        self.assertEqual(self.created(), ({}, []))

    def test_choices_guards_unknown_entity_and_malformed_talk_node(self):
        """Unknown/ambient entities and partial TaskTalk params must not raise KeyError or match ''. -G"""
        nodes = self.graphs["taskData_1"]["NodeData"]
        for param in ({}, {"npc": None, "dialogID": "A"}, {"npc": {"name": ROOM}, "dialogID": "A"},
                      {"npc": {"name": ROOM, "entity": None}, "dialogID": "A"},
                      {"npc": {"name": ROOM, "entity": [""]}, "dialogID": "A"}):
            with self.subTest(param=param):
                nodes["one"] = {"Type": "TaskTalk", "Param": param, "Output": {"__out__": ["two"]}}
                self.assertEqual(self.q.choices(b"ambient_vendor"), [])
                self.assertEqual(self.q.choices(b"left"), [])
                self.choose()
                self.choose(speaker=b"ambient_vendor")
                self.assertEqual(self.pages, [])
        self.state("one", writes=0)


if __name__ == "__main__":
    unittest.main()
