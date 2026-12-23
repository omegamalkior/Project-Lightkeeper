"""Executable contract for the optional journal checkpoint reader. Synthetic roles only. -AA"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace as Row
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ikora_journal as journal


# Progress follows links, not a numeric sort. Only the first ID belongs to the trial.
FIRST = "PnMNYdxFfMKp4z4uNzMWJM"
ROUTE = (Row(node=FIRST, index=1, kind="TaskTargetPos"),
         Row(node="after-arrival", index=7, kind="TaskTalk"),
         Row(node="later", index=3, kind="TaskTalk"))


class Store:
    def __init__(self, data):
        self.data = data
        self.profile = self
        self.writes = 0
        self.reads = 0

    def save(self):
        self.writes += 1

    def read(self, role):
        self.reads += 1
        return Row(system=lambda section: self.data[section].get(role, {}),
                   claimed=lambda section, key: role in self.data["claimed"])


class Avatar:
    def __init__(self):
        self.events = []
        self.notes = []

    def area_create(self, cls, props):
        self.props = props
        return "current"

    def entity_call(self, name, *args, eid):
        self.events.append(name)

    def log(self, line):
        self.notes.append(line)


def open_journal(data, steps=ROUTE, role=41, **props):
    def validate(definition, record):
        if not isinstance(record, dict) or "step" not in record:
            raise ValueError("Missing checkpoint")
        return record["step"] == len(definition.steps)

    gate = Row(GateSession=Avatar, DB=Store(data), rpc_index=lambda name: name, RPC_NAMES={})
    definition = Row(key="fixture", steps=steps)
    reader = journal.checkpoint_reader(gate, definition, validate)
    journal.install(gate, checkpoint=reader)
    actor = gate.GateSession()
    actor.area_create("PlayerAvatar", {"uid": role, **props})
    return actor, gate.DB


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.data = {"avatars": {"41": {"login_step": 30}, "42": {"login_step": 30}},
                     "missions": {"41": {"fixture": {"step": 0}}}, "claimed": []}
        self.record = self.data["missions"]["41"]["fixture"]

    def test_existing_quest_handler_keeps_ownership(self):
        class Native(Avatar):
            def cs_Task__TryFinishTaskNode(self, eid, task, node, *rest):
                self.events.append((eid, task, node))

        gate = Row(GateSession=Native, DB=Store(self.data), RPC_NAMES={}, rpc_index=lambda n: n)
        journal.install(gate)
        actor = gate.GateSession()
        props = {"uid": 41, "AvatarLogin_step": 30, "Task_finishedTaskRecord": {}}
        actor.area_create("PlayerAvatar", props)
        actor.cs_Task__TryFinishTaskNode("current", 501, "sample", {})
        self.assertEqual(actor.events, [("current", 501, "sample")])
        self.assertIs(gate.GateSession, Native)
        self.assertIs(actor.props, props)
        self.assertEqual(gate.RPC_NAMES, {})
        self.assertEqual(gate.DB.writes, 0)

    def test_pending_avatar_overrides_a_finished_save(self):
        # A property override can disagree with the completed character on disk.
        before = json.dumps(self.data, sort_keys=True)
        for stage in (0, 10, 20, 29, True, 30.0, "30", None):
            with self.subTest(stage=stage):
                props = {"AvatarLogin_step": stage, "Guide_triggeredTutor": {9: True}}
                actor, db = open_journal(json.loads(before), **props)
                self.assertEqual(actor.props, {"uid": 41, **props})
                self.assertEqual(actor.events, [])
                self.assertEqual((db.reads, db.writes), (0, 0))
                self.assertEqual(json.dumps(db.data, sort_keys=True), before)

        actor, db = open_journal(self.data, AvatarLogin_step=30)
        self.assertEqual(actor.events, ["Task.AcceptTask"])
        self.assertEqual((db.reads, db.writes), (1, 1))
        self.assertEqual(actor.props["Task_taskData"][10157]["currentNodeIdxs"], [1])

    def test_duplicate_and_late_arrival_cannot_change_the_checkpoint(self):
        actor, db = open_journal(self.data)
        self.assertEqual(actor.events, ["Task.AcceptTask"])
        original = json.dumps(db.data, sort_keys=True)
        request = actor.cs_Task__TryFinishTaskNode
        for sender, task, node in (("stale", 10157, FIRST), ("current", 10157, None),
                                   ("current", 10156, FIRST), ("current", 10157, "wrong")):
            request(sender, task, node, {})
        self.assertFalse(actor.notes)
        for _ in range(2):
            request("current", 10157, FIRST, {})
        self.assertEqual(len(actor.notes), 1)
        self.assertEqual(json.dumps(db.data, sort_keys=True), original)
        late, same = open_journal(db.data)
        self.record["step"] = 1  # The owner committed while the avatar was open.
        late.cs_Task__TryFinishTaskNode("current", 10157, FIRST, {})
        self.assertFalse(late.notes)
        self.assertEqual(same.writes, 0)

    def test_reopen_in_new_interpreter(self):
        _, db = open_journal(self.data)
        self.record["step"] = 1
        snapshot = json.dumps(db.data, sort_keys=True)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "synthetic-journal.json"
            path.write_text(snapshot, encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--restore-fixture"],
                cwd=tmp, capture_output=True, text=True, check=True, timeout=30,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            restored = json.loads(result.stdout)
            self.assertEqual(path.read_text(encoding="utf-8"), snapshot)
        self.assertEqual(restored, ["after-arrival", 7, [7], [1], [], [], 0])
        other, _ = open_journal(db.data, role=42)
        self.assertEqual(other.props["Task_taskData"][10157]["currentNodeIdxs"], [1])

    def test_history_follows_edges(self):
        self.record["step"] = 2
        actor, _ = open_journal(self.data)
        task = actor.props["Task_taskData"][10157]
        self.assertEqual(task["currentNodeIdxs"], [3])
        self.assertEqual(task["finishIdxs"], [1, 7])
        self.assertEqual(list(task["nodeMap"]), ["later"])
        self.assertFalse(actor.events)

    def test_malformed_finished_or_unrelated_state_never_restores_first(self):
        def absent(route=ROUTE):
            actor, db = open_journal(self.data, steps=route)
            self.assertNotIn("Task_taskData", actor.props)
            self.assertFalse(actor.events)
            self.assertEqual(db.writes, 0)
        for step in (True, 1.0, "1", -1, 3, 4, None):
            with self.subTest(step=step):
                self.record["step"] = step
                absent()
        self.record.clear()
        absent()
        self.record["step"] = 1
        for route in ((), ROUTE[::-1], (ROUTE[0], ROUTE[0]),
                      (ROUTE[0], Row(node="wrong", index=1)),
                      (Row(node=FIRST, index=2, kind="TaskTargetPos"), ROUTE[1])):
            absent(route)
        self.data["claimed"].append("41")
        absent()


if __name__ == "__main__":
    if sys.argv[1:] == ["--restore-fixture"]:
        state = json.loads(Path("synthetic-journal.json").read_text(encoding="utf-8"))
        actor, db = open_journal(state)
        actor.cs_Task__TryFinishTaskNode("current", 10157, FIRST, {})
        task = actor.props["Task_taskData"][10157]
        node, = task["nodeMap"].values()
        print(json.dumps([node["nodeID"], node["idx"], task["currentNodeIdxs"],
                          task["finishIdxs"], actor.events, actor.notes, db.writes]))
    else:
        unittest.main()
