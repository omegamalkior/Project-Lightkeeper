"""Offline equipment checks. No network or game files required."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


class EquipmentTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.server = self.root / "server"
        self.server.mkdir()
        source = Path(__file__).resolve().parents[1]
        for name in ("gate.py", "mpack.py", "equip_primary.py"):
            shutil.copyfile(source / name, self.server / name)
        if (source / "progress").is_dir():
            (self.server / "progress").mkdir()
            for module in (source / "progress").glob("*.py"):
                shutil.copyfile(module, self.server / "progress" / module.name)
        self.path = self.root / "db.json"
        self.enterContext(patch.dict(os.environ, DRGATE_DB=str(self.path),
                                     DRGATE_RELIQUARY="10", DRGATE_AVATAR="1", DRGATE_SPACENO="0"))
        self.enterContext(patch.object(sys, "path", [str(self.server), *sys.path]))
        self.enterContext(patch.dict(sys.modules))
        for name in tuple(sys.modules):
            if name in ("gate", "mpack", "progress") or name.startswith("progress."):
                sys.modules.pop(name)
        import gate
        self.gate = gate
        self.db = gate.DB
        for role in ("11", "22"):
            self.db.add_avatar(dict(roleid=role, level=7, name="Trial", prefabID="test"))
        self.db.data["unrelated"] = {"progress": 5}
        self.db.save()

    def test_restart(self):
        # Separate processes exercise the actual command and a fresh login.
        command = [sys.executable, "-I", str(self.server / "equip_primary.py"),
                   str(self.path), "11", "10", "award-a", "101"]
        subprocess.run(command, check=True, capture_output=True)
        before = self.path.read_bytes()
        subprocess.run(command, check=True, capture_output=True)
        self.assertEqual(before, self.path.read_bytes())
        script = """
import sys
sys.path.insert(0, sys.argv[1])
import gate
class Observer(gate.GateSession):
    def __init__(self): pass
    def entity_call(self, *args, **kwargs): pass
    def area_create(self, cls, props):
        assert props['level'] == 7
        return b'player'
player = Observer()
player.cs_ReqAvatarLogin(b'account', 11)
assert player.primary_weapon == ('award-a', 101)
player.cs_ReqAvatarLogin(b'account', 22)
assert player.primary_weapon is None
"""
        subprocess.run([sys.executable, "-I", "-c", script, str(self.server)], check=True)
        self.assertEqual(before, self.path.read_bytes())
        state = json.loads(before)
        self.assertEqual(state["unrelated"], {"progress": 5})
        self.assertEqual(state["equipment_v1"]["11"]["weapons"], {"award-a": 101})
        self.assertNotIn("equipment_v1", state["avatars"]["11"])

    def test_replay_after_swap(self):
        self.db.grant_and_equip_primary(11, 10, "a", 101)
        self.db.grant_and_equip_primary(11, 10, "b", 102)
        before = self.path.read_bytes()
        self.db.grant_and_equip_primary(11, 10, "a", 101)
        self.assertEqual(before, self.path.read_bytes())
        reopened = self.gate.GateDb(self.path)
        self.assertEqual(reopened.primary_weapon(11, 10), ("b", 102))
        self.assertEqual(reopened.data["equipment_v1"]["11"]["weapons"], {"a": 101, "b": 102})
        with self.assertRaises(ValueError):
            reopened.equip_primary(22, 10, "a")
        reopened.equip_primary(11, 10, "a")
        self.assertEqual(self.gate.GateDb(self.path).primary_weapon(11, 10), ("a", 101))

    def test_command_retry_and_explicit_swap(self):
        command = [sys.executable, "-I", str(self.server / "equip_primary.py"),
                   str(self.path), "11", "10"]
        for item in ("a", "b", "a"):
            subprocess.run([*command, item, "101"], check=True, capture_output=True)
        self.assertEqual(self.gate.GateDb(self.path).primary_weapon(11, 10), ("b", 101))
        subprocess.run([*command, "a", "101", "--equip-owned"], check=True, capture_output=True)
        self.assertEqual(self.gate.GateDb(self.path).primary_weapon(11, 10), ("a", 101))

    def test_command_preserves_recovery_or_refuses_migrated_save(self):
        command = [sys.executable, "-I", str(self.server / "equip_primary.py"),
                   str(self.path), "11", "10", "a", "101", "--equip-owned"]
        for role, character, definition in ((11, 10, 101), (22, 20, 102)):
            for copy_id in ("a", "b"):
                self.db.grant_and_equip_primary(role, character, copy_id, definition)
        if not (self.server / "progress").is_dir():
            # Standalone builds must leave a newer writer's metadata untouched.
            self.db.data["lightkeeper_progress"] = {"revision": 7}
            self.db.save()
            before = self.path.read_bytes()
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn("progress", result.stderr)
            self.assertEqual(self.path.read_bytes(), before)
            return

        from progress.game import CharacterStore, GameProfile
        db = CharacterStore(self.path)
        def clear(draft):
            del draft.system("equipment")["primary"]["20"]
            return True
        db.profile.transact("22", clear)
        before = self.path.read_bytes()
        subprocess.run(command, check=True, capture_output=True)
        active = CharacterStore(self.path)
        recovered = self.root / "recovered.json"
        GameProfile.recover_to(self.path, recovered)
        self.assertEqual(recovered.read_bytes(), before)
        previous = CharacterStore(recovered)
        self.assertEqual(active.profile.revision, previous.profile.revision + 1)
        self.assertEqual(active.primary_weapon(11, 10), ("a", 101))
        self.assertEqual(previous.primary_weapon(11, 10), ("b", 101))
        for store in (active, previous):
            self.assertIsNone(store.primary_weapon(22, 20))
            self.assertEqual(store.data["equipment_v1"]["22"]["weapons"], {"a": 102, "b": 102})

    def test_stale_writer(self):
        stale = self.gate.GateDb(str(self.path))
        self.db.grant_and_equip_primary(11, 10, "a", 101)
        before = self.path.read_bytes()
        with self.assertRaisesRegex(RuntimeError, "Reload"):
            stale.grant_and_equip_primary(11, 10, "b", 102)
        self.assertNotIn("equipment_v1", stale.data)
        with self.assertRaises(RuntimeError):
            stale.save()
        self.assertEqual(before, self.path.read_bytes())
        fresh = self.gate.GateDb(self.path)
        fresh.grant_and_equip_primary(11, 10, "b", 102)
        self.assertEqual(self.gate.GateDb(self.path).data["equipment_v1"]["11"]["weapons"],
                         {"a": 101, "b": 102})

    def test_swap(self):
        self.db.grant_and_equip_primary(11, 10, "a", 101)
        self.db.grant_and_equip_primary(11, 10, "b", 101)
        db = self.gate.GateDb(str(self.path))
        self.assertEqual(db.primary_weapon(11, 10), ("b", 101))
        self.assertIsNone(db.primary_weapon(11, 20))
        self.assertEqual(db.data["equipment_v1"]["11"]["weapons"], {"a": 101, "b": 101})

    def test_rejections_and_failed_save(self):
        self.db.grant_and_equip_primary(11, 10, "a", 101)
        before = self.path.read_bytes()
        for args in [(33, 10, "b", 102), (11, 10, "a", 102), (11, 0, "a", 101),
                     (11, 10, "", 101), (11, 10, "c", True)]:
            with self.assertRaises(ValueError):
                self.db.grant_and_equip_primary(*args)
        with patch.object(os, "replace", side_effect=OSError("write failed")):
            with self.assertRaises(OSError):
                self.db.grant_and_equip_primary(11, 10, "b", 102)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.db.data, json.loads(before))


if __name__ == "__main__":
    unittest.main()
