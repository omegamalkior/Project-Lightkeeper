"""A synthetic quest on upstream's quest engine, for the test_quest_* files: real server modules, a real GateSession
without a wire, and the real store on a disposable file. No game tables: every taskData_<id> is the graph of the test
(or the one that `self.scripts` has for that quest), every other table is what the test puts into `self.tables`."""
from copy import deepcopy
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from _gate_fixture import SERVER, forget_server_modules, wire_free_session

ROLE = "1001"
OLD = 90001  # a quest that the fixture's player finished long ago


def plain():
    """Two steps that the client reports, and the end."""
    return {
        "StartNodeID": "one", "TaskData": {},
        "NodeData": {
            "one": {"Type": "TaskTargetPos", "Param": {"idx": 7}, "Output": {"__out__": ["two"]}},
            "two": {"Type": "TaskTargetPos", "Param": {"idx": 3}, "Output": {"__out__": ["end"]}},
            "end": {"Type": "TaskFinishNode", "Param": {}, "Output": {}},
        },
    }


class QuestCase(unittest.TestCase):
    """setUp gives: self.gate, self.quests (the module), self.graph, self.scripts, self.tables, self.task/self.key
    (quests.FIRST), self.actor (the session), self.q (its Quests), self.commits (the character as each write of the
    store left it), self.at_login (Quests.props() of the session), self.timers (what the engine wants to do later: the tests have no clock, nothing runs by itself)."""
    CHARACTER = {"quests": {}, "questsDone": {str(OLD): 1}, "untouched": {"counter": 5}}

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.path = self.root / "gate_db.json"
        self.enterContext(patch.dict(os.environ, DRGATE_DB=str(self.path)))
        self.enterContext(patch.object(sys, "path", [str(SERVER), *sys.path]))
        self.enterContext(patch.dict(sys.modules))
        forget_server_modules()
        import gate  # first: the other server modules import one another through it
        import quests
        import steps
        self.gate, self.quests = gate, quests
        self.timers = []
        self.enterContext(patch.object(steps.Step, "later", lambda step, seconds, what: self.timers.append((seconds, what))))
        self.graph, self.scripts, self.tables = plain(), {OLD: plain()}, self.world()
        self.enterContext(patch.object(gate, "LOGF", lambda *a: None))
        self.enterContext(patch.object(gate, "game_table", side_effect=self.table))
        self.task = quests.FIRST
        self.key = str(self.task)
        self.commits = []
        self.open(self.CHARACTER)

    def world(self):
        """The tables of the test, besides the scripts of the quests."""
        return {}

    def login(self):
        """What a test class does with each new session before its quests are read."""

    def table(self, name):
        if name.startswith("taskData_"):
            return self.scripts.get(int(name[9:]), self.graph)
        return self.tables.get(name, {})

    def forget_tables(self):
        """A test has changed a table or a script after the first login: what the server has kept of them is read again."""
        for module in list(sys.modules.values()):
            file = getattr(module, "__file__", None)
            if file and Path(file).parent == SERVER:
                for thing in list(vars(module).values()):
                    if callable(getattr(thing, "cache_clear", None)):
                        thing.cache_clear()

    def open(self, saved=None):
        """The player logs in: a new store object over the file, a new session. saved: the character as a snapshot
        of self.commits has it (the file goes back to that write), or the fields of a new character. None: the file
        as it is."""
        gate = self.gate
        if saved is not None:
            for file in self.root.iterdir():
                file.unlink()
            gate.DB = gate.GateDb(self.path)
            gate.DB.add_avatar({**deepcopy(saved), "roleid": ROLE})
        else:
            gate.DB = gate.GateDb(self.path)
        write = gate.DB.write

        def counted():
            result = write()
            self.commits.append(deepcopy(gate.DB.avatars()[ROLE]))
            return result

        gate.DB.write = counted
        self.actor = wire_free_session(gate, gate.DB.avatars()[ROLE], b"fixture")
        self.logged = self.actor.logged
        self.actor.spaceno, self.actor.dungeon = 1, None
        self.actor.filled = self.actor.space_id = "space-1"  # he stands in the place: nothing is held back (Quests.loading)
        self.actor.position, self.actor.arrived, self.actor.settled = (0.0, 0.0, 0.0), True, True
        self.actor.entity_call, self.actor.set_attr, self.actor.set_props = Mock(), Mock(), Mock()
        self.actor.later = lambda seconds, step, what: self.timers.append((seconds, what))
        self.q = self.actor.quests
        self.forget_tables()
        self.login()
        self.at_login = self.q.props()  # the login reads the saved quests, and the client gets this of them

    def saved(self):
        """The character as the file has it now."""
        return self.gate.GateDb(self.path).avatars()[ROLE]

    def start(self):
        self.q.prepare()
        self.q.arrive()

    def hit(self, node, quest=None):
        """The client reports a step as done."""
        self.actor.cs_Task__TryFinishTaskNode(b"fixture", self.task if quest is None else quest, node, {})

    def calls(self, about="Task."):
        """The names of what the client was told about quests, in order."""
        return [call.args[0] for call in self.actor.entity_call.call_args_list if call.args[0].startswith(about)]

    def reject(self, action):
        """The disk refuses the write: the action fails, the file and the character are as they were saved last, and the
        client does not hear that the quest went on. (The store undoes all that is not on the disk when a write fails, so
        what the session only had in memory is saved first: the baseline is a saved one.)"""
        self.gate.DB.save()
        before, on_disk = deepcopy(self.actor.avatar), self.path.read_bytes()
        prior = (self.calls(""), len(self.commits))
        with patch.object(os, "replace", side_effect=OSError("fixture write failed")):
            with self.assertRaisesRegex(OSError, "fixture write failed"):
                action()
        self.assertEqual(self.path.read_bytes(), on_disk)
        self.assertEqual((self.calls(""), len(self.commits)), prior)
        self.assertEqual(self.actor.avatar, before)
