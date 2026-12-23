"""Isolated admission, reconnect and outgoing journal packet tests. -AA"""
from contextlib import contextmanager
from copy import deepcopy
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
        source = Path(__file__).resolve().parents[1]
        names = ["ikora_journal"]
        if wire:
            names.extend(["gate", "mpack", "drserver"])
            # Current releases split avatar creation across these modules.
            # Never depend on a previous test adding its server to sys.path.
            for name in ("abilities", "characters", "combat", "enemies", "prologue", "quests", "rewards"):
                if (source / (name + ".py")).is_file():
                    names.append(name)
        for name in names:
            shutil.copyfile(source / (name + ".py"), server / (name + ".py"))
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
    def test_transactional_admission_and_refusal(self):
        class Store:
            def __init__(self):
                self.snapshot = {"avatars": {"4": {"login_step": 30}}, "other": [7]}
                self.writable = False
                self.commits = 0

            @property
            def data(self):
                return self.snapshot

            def transact(self, update):
                draft = deepcopy(self.snapshot)
                if not update(draft) or not self.writable:
                    return False
                self.snapshot = draft
                self.commits += 1
                return True

        with trial() as (_, journal):
            db = Store()
            self.assertFalse(journal.admit(db, "4"))
            self.assertNotIn("ikora_journals", db.data)
            db.writable = True
            self.assertTrue(journal.admit(db, "4"))
            self.assertTrue(journal.admit(db, "4"))
            self.assertFalse(journal.admit(db, "absent"))
            self.assertEqual(db.commits, 1)
            self.assertEqual(db.data["other"], [7])
            self.assertEqual(db.data["ikora_journals"]["4"],
                             {"completed": [10156], "active": 10157})

    def test_pending_role_is_admitted_only_after_creation(self):
        with trial() as (_, journal):
            db = Mock()
            character = {"roleid": "4", "login_step": 29}
            db.data = {"avatars": {"4": character}}
            for step in (29, 0, False, "30", 30.0, None):
                character["login_step"] = step
                self.assertFalse(journal.admit(db, "4"))
            self.assertNotIn("ikora_journals", db.data)
            db.save.assert_not_called()
            character["login_step"] = 30
            self.assertTrue(journal.admit(db, "4"))
            self.assertTrue(journal.admit(db, "4"))
            db.save.assert_called_once_with()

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
                               ("DRGATE_SPACENO", "0"), ("DRGATE_PROPS_IN", "param"),
                               ("DRGATE_PROPS", '{"uid":42}')):
                with patch.dict(os.environ, {key: value}), self.assertRaises(ValueError):
                    journal.prepare(root / "server")
            self.assertFalse((root / "runtime").exists())
            with patch.dict(os.environ, DRGATE_PROPS='{"level":7}'):
                journal.prepare(root / "server")
            self.assertTrue((root / "runtime" / "ikora-journal").is_dir())


class JournalWire(unittest.TestCase):
    @staticmethod
    def seed(root, journals=None):
        # Use a fresh file so a read-only store can load its own copy.
        path = root / "runtime" / "ikora-journal" / "avatars.json"
        path.parent.mkdir(parents=True)
        avatars = {role: {"roleid": role, "login_step": step}
                   for role, step in (("41", 30), ("42", 30), ("43", 29))}
        path.write_text(json.dumps({"avatars": avatars, "ikora_journals": journals or {}}),
                        encoding="utf-8")
        return path

    def test_avatar_and_restart(self):
        with trial(wire=True) as (root, _):
            path = self.seed(root, {"42": {"completed": []}})
            import drserver
            gate = drserver.gate
            pb = gate.pb_parse
            typed = hasattr(gate, "aoi_prop")
            map_op, list_op = (38, 37) if typed else (45, 44)
            self.assertEqual(Path(gate.DB.path), path)

            def login(uid, *, stage=None):
                avatar = gate.GateSession(None, ("127.0.0.1", 0), bytes(6))
                sent = []
                avatar.log = lambda msg: None
                avatar.call = lambda name, body: sent.append((name, pb(body)))
                if stage is None:
                    avatar.avatar_login(uid)
                else:
                    avatar.area_create("PlayerAvatar", {"uid": uid, "AvatarLogin_step": stage})
                self.assertEqual(sent[0][0], "area_create_entity")
                entity = sent[0][1]
                self.assertEqual(entity[1], [b"PlayerAvatar"])
                props = [pb(b) for b in pb(entity[6][0])[3]]
                by_name = {pb(p[2][0])[4][0]: p for p in props}
                return entity[2], by_name, [f for name, f in sent if name == "entity_method"]

            def entries(item):
                return [pb(b) for b in pb(item[4][0]).get(2, [])]

            def check_calls(eid, calls, *prefix):
                expected = list(prefix)
                if hasattr(gate.GateSession, "open_shops"):
                    expected.append("ShopVendor.ReceiveGoodsInfo")
                expected.append("OnTeleportIn")
                self.assertEqual(len(calls), len(expected))
                for call, method in zip(calls, expected):
                    self.assertEqual(call[1], eid)
                    self.assertEqual(gate.unzigzag(pb(call[3][0])[2][0]), gate.rpc_index(method))

            # Exercise the same outgoing override on servers that predate
            # avatar_login's support for supplying it from configuration.
            before = path.read_bytes()
            _, props, calls = login(41, stage=29)
            self.assertEqual(pb(props[b"AvatarLogin_step"][3][0])[1], [29])
            self.assertNotIn(b"Task_taskData", props)
            self.assertFalse(calls)
            self.assertEqual(path.read_bytes(), before)

            for restart in (False, True):
                if restart:
                    before = path.read_bytes()
                    gate.DB = gate.GateDb(str(path))
                eid, props, calls = login(41)
                if hasattr(gate, "quests"):
                    # Native quests start after arrival. An empty journal at
                    # avatar creation is not permission to seed the trial.
                    self.assertIn(b"Task_finishedTaskRecord", props)
                    self.assertNotIn(b"Task_taskData", props)
                    check_calls(eid, calls)
                    self.assertEqual(path.read_bytes(), before)
                    continue
                task_map = props[b"Task_taskData"]
                # A duplicate operation here would override the map assignment.
                self.assertEqual(task_map[1], [10])
                record, = entries(task_map)
                self.assertEqual(record[1], [map_op])
                self.assertEqual(pb(record[2][0])[1], [10157])
                fields = {pb(f[2][0])[4][0]: f for f in entries(record)}
                for name, value in ((b"taskID", 10157), (b"taskAcceptStatus", 2)):
                    self.assertEqual(pb(fields[name][3][0])[1], [value])
                self.assertEqual(fields[b"nodeMap"][1], [map_op])
                node, = entries(fields[b"nodeMap"])
                self.assertEqual(node[1], [map_op])
                first = b"PnMNYdxFfMKp4z4uNzMWJM"
                self.assertEqual(pb(node[2][0])[4], [first])
                detail = {pb(f[2][0])[4][0]: f for f in entries(node)}
                self.assertEqual(pb(detail[b"nodeID"][3][0])[4], [first])
                self.assertEqual(pb(detail[b"idx"][3][0])[1], [1])
                self.assertEqual(fields[b"currentNodeIdxs"][1], [list_op])
                current, = entries(fields[b"currentNodeIdxs"])
                if typed:
                    self.assertEqual(detail[b"nodeID"][1], [36])
                    for scalar in (current, detail[b"idx"], detail[b"finished"]):
                        self.assertEqual(scalar[1], [34])
                self.assertEqual(pb(current[3][0])[1], [1])
                self.assertEqual(detail[b"customData"][1], [map_op])
                self.assertFalse(entries(detail[b"customData"]))
                self.assertEqual(pb(detail[b"finished"][3][0])[1], [0])
                self.assertNotIn(b"childNodeList", detail)
                self.assertEqual(fields[b"finishIdxs"][1], [list_op])
                self.assertFalse(entries(fields[b"finishIdxs"]))
                check_calls(eid, calls, "Task.AcceptTask")
                self.assertEqual(gate.mpack.unpack(calls[0][11][0]), [10157])
                self.assertEqual(json.loads(path.read_bytes())["ikora_journals"]["41"],
                                 {"completed": [10156], "active": 10157})
                if restart:
                    self.assertEqual(path.read_bytes(), before)
            eid, props, calls = login(42)
            self.assertNotIn(b"Task_taskData", props)
            check_calls(eid, calls)
            eid, props, calls = login(43)
            self.assertNotIn(b"Task_taskData", props)
            check_calls(eid, calls)
            self.assertNotIn("43", gate.DB.data["ikora_journals"])
            self.assertFalse((root / "runtime" / "haven-dialogue").exists())
            self.assertNotIn("walk", sys.modules)

    def test_list_and_map_operations(self):
        with trial(wire=True):
            import gate
            for container, kind in (([{}], 9), ({"nested": []}, 10)):
                if hasattr(gate, "aoi_prop"):
                    nested = gate.pb_parse(gate.prop_field(container))
                    self.assertEqual(nested[1], [kind + 28])
                    field, = gate.pb_parse(gate.aoi_prop(1, {"example": container}))[3]
                    outer = gate.pb_parse(field)
                    self.assertEqual(outer[1], [kind])
                else:
                    nested = gate.pb_parse(gate.prop_item(container))
                    self.assertEqual(nested[1], [44 if kind == 9 else 45])
                    outer = gate.pb_parse(gate.prop_item(container, top=False))
                    self.assertNotIn(1, outer)
                self.assertEqual(outer[4], nested[4])

    def test_finish_request_reaches_its_owner(self):
        with trial(wire=True) as (root, journal):
            self.seed(root)
            import drserver
            gate = drserver.gate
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

            if hasattr(gate, "quests"):
                # Exercise the inherited dispatch with a synthetic active task.
                with patch.object(player, "quests") as owner, \
                        patch.object(gate.quests, "script", return_value={"fixture": True}):
                    owner.active.return_value = {"501": {}}
                    owner.node.return_value = {"Type": "TaskTargetPos"}
                    request(current, 502, "other", {})
                    request(current, 501, "sample", {})
                    owner.finish.assert_called_once_with(501, "sample")
                self.assertEqual(observed(), 0)
                self.assertEqual(path.read_bytes(), saved)
                return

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
