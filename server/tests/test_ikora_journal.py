"""Isolated admission, reconnect and outgoing journal packet tests. -AA"""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch


@contextmanager
def trial(*, wire=False):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        server = root / "server"
        server.mkdir()
        names = ["ikora_journal"]
        if wire:
            names.extend(["gate", "mpack", "drserver"])
        for name in names:
            shutil.copyfile(Path(__file__).resolve().parents[1] / (name + ".py"),
                            server / (name + ".py"))
        with patch.dict(os.environ), patch.dict(sys.modules), \
                patch.object(sys, "path", [str(server), *sys.path]):
            for key in list(os.environ):
                if key.startswith(("DRGATE_", "LIGHTKEEPER_")):
                    del os.environ[key]
            for name in names + ["walk"]:
                sys.modules.pop(name, None)
            os.environ["LIGHTKEEPER_IKORA_JOURNAL"] = "after-10156"
            import ikora_journal
            yield root, ikora_journal


class Admission(unittest.TestCase):
    def test_eligibility_and_retry(self):
        with trial() as (_, journal):
            db = Mock()
            original = db.data = {
                "avatars": {str(i): {} for i in range(5)},
                "ikora_journals": {
                    "1": {"completed": []},
                    "2": {"completed": [10156, 10157]},
                    "3": {"completed": [10156], "active": 10161},
                    "4": {"completed": [10156], "other": "keep"},
                },
            }
            for role in ("1", "2", "3", "absent"):
                self.assertFalse(journal.admit(db, role))
            db.save.assert_not_called()
            db.save.side_effect = OSError("simulated failure")
            with self.assertRaises(OSError):
                journal.admit(db, "4")
            self.assertIs(db.data, original)
            db.save.side_effect = None
            self.assertTrue(journal.admit(db, "4"))
            self.assertTrue(journal.admit(db, "4"))
            self.assertEqual(db.save.call_count, 2)
            self.assertEqual(db.data["ikora_journals"]["4"],
                             {"completed": [10156], "active": 10157, "other": "keep"})

    def test_bad_checkpoint_never_becomes_eligible(self):
        with trial() as (_, journal):
            db = Mock()
            for bad in (None, {}, {"completed": "10156"}, {"completed": [10156.0]}):
                db.data = {"avatars": {"5": {}}, "ikora_journals": {"5": bad}}
                with self.assertRaises(ValueError):
                    journal.admit(db, "5")
                db.save.assert_not_called()

    def test_no_mixed_modes(self):
        with trial() as (root, journal):
            for key, value in (("LIGHTKEEPER_HAVEN_TRIAL", "unused"),
                               ("LIGHTKEEPER_HAVEN_PANEL", "unused"),
                               ("LIGHTKEEPER_IKORA_JOURNAL", "unknown"),
                               ("DRGATE_SPACENO", "0"), ("DRGATE_PROPS_IN", "param")):
                with patch.dict(os.environ, {key: value}), self.assertRaises(ValueError):
                    journal.prepare(root / "server")
            self.assertFalse((root / "runtime").exists())


class JournalWire(unittest.TestCase):
    def test_avatar_and_restart(self):
        with trial(wire=True) as (root, _):
            import drserver
            gate = drserver.gate
            pb = gate.pb_parse
            path = root / "runtime" / "ikora-journal" / "avatars.json"
            self.assertEqual(Path(gate.DB.path), path)
            gate.DB.data = {"avatars": {"41": {}, "42": {}},
                            "ikora_journals": {"42": {"completed": []}}}

            def login(uid):
                avatar = gate.GateSession(None, ("127.0.0.1", 0), bytes(6))
                sent = []
                avatar.log = lambda msg: None
                avatar.call = lambda name, body: sent.append((name, pb(body)))
                avatar.avatar_login(uid)
                self.assertEqual(sent[0][0], "area_create_entity")
                entity = sent[0][1]
                self.assertEqual(entity[1], [b"PlayerAvatar"])
                props = [pb(b) for b in pb(entity[6][0])[3]]
                by_name = {pb(p[2][0])[4][0]: p for p in props}
                return entity[2], by_name, [f for name, f in sent if name == "entity_method"]

            def entries(item):
                return [pb(b) for b in pb(item[4][0]).get(2, [])]

            for restart in (False, True):
                if restart:
                    before = path.read_bytes()
                    gate.DB = gate.GateDb(str(path))
                eid, props, calls = login(41)
                task_map = props[b"Task_taskData"]
                # A duplicate operation here would override the map assignment.
                self.assertEqual(task_map[1], [10])
                record, = entries(task_map)
                self.assertEqual(record[1], [45])
                self.assertEqual(pb(record[2][0])[1], [10157])
                fields = {pb(f[2][0])[4][0]: f for f in entries(record)}
                for name, value in ((b"taskID", 10157), (b"taskAcceptStatus", 2)):
                    self.assertEqual(pb(fields[name][3][0])[1], [value])
                self.assertEqual(fields[b"nodeMap"][1], [45])
                node, = entries(fields[b"nodeMap"])
                self.assertEqual(node[1], [45])
                first = b"PnMNYdxFfMKp4z4uNzMWJM"
                self.assertEqual(pb(node[2][0])[4], [first])
                detail = {pb(f[2][0])[4][0]: f for f in entries(node)}
                self.assertEqual(pb(detail[b"nodeID"][3][0])[4], [first])
                self.assertEqual(detail[b"customData"][1], [45])
                self.assertFalse(entries(detail[b"customData"]))
                self.assertEqual(pb(detail[b"finished"][3][0])[1], [0])
                self.assertNotIn(b"childNodeList", detail)
                self.assertEqual(fields[b"finishIdxs"][1], [44])
                self.assertFalse(entries(fields[b"finishIdxs"]))
                self.assertEqual(len(calls), 2)
                for call, method in zip(calls, ("Task.AcceptTask", "OnTeleportIn")):
                    self.assertEqual(call[1], eid)
                    self.assertEqual(gate.unzigzag(pb(call[3][0])[2][0]), gate.rpc_index(method))
                self.assertEqual(gate.mpack.unpack(calls[0][11][0]), [10157])
                self.assertEqual(json.loads(path.read_bytes())["ikora_journals"]["41"],
                                 {"completed": [10156], "active": 10157})
                if restart:
                    self.assertEqual(path.read_bytes(), before)
            _, props, calls = login(42)
            self.assertNotIn(b"Task_taskData", props)
            self.assertEqual(len(calls), 1)
            self.assertFalse((root / "runtime" / "haven-dialogue").exists())
            self.assertNotIn("walk", sys.modules)

    def test_list_and_map_operations(self):
        with trial(wire=True):
            import gate
            for container, kind in (([{}], 44), ({"nested": []}, 45)):
                nested = gate.pb_parse(gate.prop_item(container))
                self.assertEqual(nested[1], [kind])
                outer = gate.pb_parse(gate.prop_item(container, top=False))
                self.assertNotIn(1, outer)
                self.assertEqual(outer[4], nested[4])

    def test_finish_request_is_evidence_only(self):
        with trial(wire=True) as (_, journal):
            import drserver
            gate = drserver.gate
            gate.DB.data["avatars"] = {"41": {}, "42": {}}
            player = gate.GateSession(None, ("127.0.0.1", 0), bytes(6))
            messages = []
            player.log = messages.append
            player.call = Mock()
            player.avatar_login(41)
            old = player.avatar_id
            player.avatar_login(42)
            current = player.avatar_id
            path = Path(gate.DB.path)
            saved = path.read_bytes()
            op = gate.rpc_index("Task.TryFinishTaskNode")

            def request(eid, *args):
                player.on_game_entity_method({
                    1: [eid], 3: [gate.pb_field(2, gate.zigzag(op))],
                    11: [gate.mpack.pack(list(args))],
                })

            def observed():
                return sum(m.startswith("Ikora journal received") for m in messages)

            first = journal.FIRST_OBJECTIVE
            request(old, 10157, first, {})
            request(current, 10156, first, {})
            request(current, 10157)
            request(current, 10157, None, {})
            request(current, 10157, 9, {})
            request(current, 10157, "another-node", {})
            self.assertEqual(observed(), 0)
            for _ in range(2):
                request(current, 10157, first, {})
            self.assertEqual(observed(), 1)
            self.assertEqual(path.read_bytes(), saved)
            self.assertEqual(gate.DB.data, json.loads(saved))


if __name__ == "__main__":
    unittest.main()
