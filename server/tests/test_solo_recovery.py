"""Offline regression checks for solo accessibility, party-absent recovery, and fallback safety. -G"""
import math
import os
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


SERVER = Path(__file__).resolve().parents[1]


class SoloRecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(cls.enterClassContext(tempfile.TemporaryDirectory(dir=SERVER / "tests")))
        cls.code = root / "server"
        cls.code.mkdir()
        cls.enterClassContext(patch.dict(sys.modules))
        # Every module of the server: upstream adds parts often, and gate imports all of them.
        for source in SERVER.glob("*.py"):
            shutil.copyfile(source, cls.code / source.name)
            sys.modules.pop(source.stem, None)
        if (SERVER / "progress").is_dir():
            pkg = cls.code / "progress"
            pkg.mkdir()
            for src in (SERVER / "progress").glob("*.py"):
                shutil.copyfile(src, pkg / src.name)
            for mod_name in tuple(sys.modules):
                if mod_name == "progress" or mod_name.startswith("progress."):
                    del sys.modules[mod_name]
        cls.enterClassContext(patch.object(sys, "path", [str(cls.code)] + sys.path))
        env = {k: v for k, v in os.environ.items() if not k.startswith("DRGATE_")}
        env["DRGATE_DB"] = str(root / "solo_empty.json")
        cls.enterClassContext(patch.dict(os.environ, env, clear=True))
        import gate  # first: the parts import each other through it
        import combat
        import enemies
        import prologue

        cls.combat = combat
        cls.enemies = enemies
        cls.gate = gate
        cls.prologue = prologue

    def make_scene(self, party_case="missing"):
        """A real session without a connection: what it would tell the client is kept here."""
        scene = self.gate.GateSession(SimpleNamespace(transport=None), ("127.0.0.1", 0), bytes(6))
        scene.avatar, scene.avatar_id = {"teamLevel": 1}, b"solo_player"
        scene.arrived, scene.position, scene.yaw = True, (0.0, 0.0, 0.0), 0.25
        scene.spaceno, scene.dungeon, scene.back = 100201, None, None
        scene.guids = {b"solo_player": 1}
        scene.moves, scene.states, scene.reports, scene.changes = [], [], [], []
        scene.log, scene.later = Mock(), Mock()
        if party_case != "missing":
            scene.party = {"null": None, "empty_list": [], "empty_map": {}}[party_case]

        def teleport(pos, yaw):
            scene.moves.append((list(pos), float(yaw)))
            scene.position = tuple(pos)
            scene.yaw = float(yaw)
            scene.arrived = False

        def set_props(actor, props):
            if actor == scene.avatar_id:
                scene.changes.append(dict(props))

        def entity_call(name, *args, **kw):
            if name == "State.Handle" and kw.get("eid") == scene.avatar_id:
                scene.states.append((args[0], dict(args[1])))
            elif name == "Revive.SyncDeadInfo" and kw.get("eid") == scene.avatar_id:
                scene.reports.append(dict(args[0]))

        scene.teleport = teleport
        scene.set_props = set_props
        scene.entity_call = entity_call
        scene.enemies.safe = (4.0, 5.0, 6.0)
        scene.combat.full = {"hp": 100.0, "shield": 40.0}
        scene.combat.life = scene.combat.full.copy()
        scene.combat.recovery = {"hp": 10.0, "shield": 4.0}
        scene.combat.depth = -10.0
        return scene

    def test_absent_null_and_empty_party_states_recover_identically(self):
        revive_rpc = self.gate.GateSession.cs_Revive__Revive
        report_rpc = self.gate.GateSession.cs_Revive__ReqSyncKillInfo
        for party_case in ("missing", "null", "empty_list", "empty_map"):
            with self.subTest(party_case=party_case):
                clock = [1000.0]
                fake_time = SimpleNamespace(monotonic=lambda: clock[0], time=lambda: clock[0])
                with patch.object(self.combat, "time", fake_time), \
                        patch.object(self.enemies, "time", fake_time), \
                        patch.object(self.enemies, "position_info", lambda *a, **kw: b""), \
                        patch.object(self.gate, "game_table", return_value={}):
                    scene = self.make_scene(party_case)
                    party_before = repr(vars(scene).get("party", "missing"))
                    c = scene.combat

                    # Healthy revive is inert.
                    revive_rpc(scene, scene.avatar_id)
                    self.assertEqual((scene.moves, scene.changes, scene.states), ([], [], []))

                    # Fall below depth clears recovery_at immediately and ignores duplicate fall/heal.
                    anchor = ((1.0, 2.0, 3.0), 0.75)
                    scene.way_back = lambda: anchor
                    scene.position = (0.0, -15.0, 0.0)
                    c.tick(clock[0])
                    self.assertTrue(c.dead)
                    self.assertIsNone(c.recovery_at)
                    c.fall((999.0, 999.0, 999.0), 0.0)
                    c.heal(50.0)
                    self.assertEqual(c.life, {"hp": 0.0, "shield": 0.0})
                    self.assertEqual(c.back, anchor)

                    report_rpc(scene, scene.avatar_id)
                    self.assertEqual(scene.reports[-1], {"pve": True})

                    revive_rpc(scene, scene.avatar_id)
                    self.assertFalse(c.dead)
                    self.assertEqual(c.life, c.full)
                    self.assertEqual(scene.moves[-1], ([1.0, 2.0, 3.0], 0.75))
                    until = c.hurt
                    clock[0] += 1.0
                    revive_rpc(scene, scene.avatar_id)
                    self.assertEqual(c.hurt, until)
                    self.assertEqual(len(scene.moves), 1)

                    # Fresh Combat reconstruction while down discards old death state.
                    scene.arrived = True
                    c.fall((10.0, 11.0, 12.0), 1.5)
                    self.assertTrue(c.dead)
                    scene.combat = reset = self.combat.Combat(scene)
                    revive_rpc(scene, scene.avatar_id)
                    self.assertEqual(len(scene.moves), 1)
                    self.assertTrue(c.dead)
                    self.assertFalse(reset.dead)
                    self.assertEqual(repr(vars(scene).get("party", "missing")), party_before)

    def test_lethal_hit_without_safe_anchor_falls_back_cleanly(self):
        revive_rpc = self.gate.GateSession.cs_Revive__Revive
        clock = [500.0]
        fake_time = SimpleNamespace(monotonic=lambda: clock[0])
        with patch.object(self.combat, "time", fake_time), \
                patch.object(self.gate, "game_table", return_value={}), \
                patch.object(self.gate, "SPAWN", [8.0, 9.0, 10.0]):
            # When enemies.safe is None but position is known, fall back to (position, yaw).
            scene = self.make_scene()
            scene.back = None
            scene.enemies.safe = None
            scene.position = (5.0, 6.0, 7.0)
            scene.yaw = 0.5
            killer = SimpleNamespace(eid=b"e1", prefab_id="p1", pos=(5.0, 6.0, 9.0)), 500.0, "s1"
            scene.combat.bullets[1] = killer
            scene.combat.hit(1)
            self.assertTrue(scene.combat.dead)
            self.assertIsNone(scene.combat.recovery_at)
            self.assertEqual(scene.combat.back, ((5.0, 6.0, 7.0), 0.5))
            revive_rpc(scene, scene.avatar_id)
            self.assertFalse(scene.combat.dead)
            self.assertEqual(scene.moves[-1], ([5.0, 6.0, 7.0], 0.5))

            # When both enemies.safe and position are None, fall back to way_back().
            scene2 = self.make_scene()
            scene2.back = None
            scene2.enemies.safe = None
            scene2.position = None
            scene2.combat.bullets[2] = None, 500.0, None  # the ground: an enemy is only where the player has a place too
            scene2.combat.hit(2)
            self.assertTrue(scene2.combat.dead)
            self.assertEqual(scene2.combat.back, ([8.0, 9.0, 10.0], 0.0))
            revive_rpc(scene2, scene2.avatar_id)
            self.assertFalse(scene2.combat.dead)
            self.assertEqual(scene2.moves[-1], ([8.0, 9.0, 10.0], 0.0))

    def test_tick_handles_none_position_and_full_health_fast_path(self):
        clock = [100.0]
        with patch.object(self.combat, "time", SimpleNamespace(monotonic=lambda: clock[0])):
            scene = self.make_scene()
            scene.position = None
            c = scene.combat
            c.hurt = 0.0
            c.recovery_at = 99.0
            c.tick(100.0)
            self.assertFalse(c.dead)
            self.assertEqual(scene.changes, [])

            # Damaged actor with position=None still recovers normally after HEALTH_AFTER.
            c.life = {"hp": 50.0, "shield": 10.0}
            c.hurt = 100.0
            c.tick(102.5)
            self.assertEqual(c.life["hp"], 50.0)
            c.tick(103.5)
            self.assertAlmostEqual(c.life["hp"], 60.0)
            self.assertEqual(c.life["shield"], 10.0)

    def test_way_back_rejects_malformed_tables_and_skips_unused_landmine_read(self):
        scene = SimpleNamespace(spaceno=100201, back=None)  # no checkpoint of a mission: the tables say where
        way_back = self.gate.GateSession.way_back

        # Empty script/key must not read OfflineLandMineData.
        calls = []
        with patch.object(self.gate, "game_table", side_effect=lambda name: calls.append(name) or {}), \
                patch.object(self.gate, "SPAWN", [8.0, 9.0, 10.0]):
            pos, yaw = way_back(scene)
            self.assertEqual((pos, yaw), ([8.0, 9.0, 10.0], 0.0))
            self.assertEqual(calls, ["SpaceData"])
            pos[0] = 999.0
            self.assertEqual(self.gate.SPAWN, [8.0, 9.0, 10.0])

        # Valid SpaceData and OfflineLandMineData work unchanged.
        tables = {
            "SpaceData": {"100201": {"fallRebornPos": [1.0, 3.0, 5.0, 0.5]}},
            "Ets2Data/OfflineLandMineData": {
                "x": {
                    "a": {
                        "position": [1.0, 1.0, 1.0],
                        "teleportAngle": 90,
                        "revivePosList": [
                            {"landminePos": [9.0, 9.0, 9.0]},
                            {"landminePos": [2.0, 1.0, 1.0]},
                        ],
                    }
                }
            },
        }
        with patch.object(self.gate, "game_table", side_effect=lambda name: tables.get(name, {})), \
                patch.object(self.gate, "SPAWN", [8.0, 9.0, 10.0]):
            self.assertEqual(way_back(scene), ([1.0, 3.0, 5.0], 0.5))
            self.assertEqual(way_back(scene, "x", "a"), ([2.0, 1.0, 1.0], math.pi / 2))
            tables["SpaceData"]["100201"]["fallRebornPos"] = [1.0, 2.0, 3.0, 4.0, 5.0]  # the game has rows with a fifth number
            self.assertEqual(way_back(scene), ([1.0, 2.0, 3.0], 4.0))

        # Malformed fallRebornPos rows fall back safely to SPAWN instead of crashing or returning 2D coords.
        bad_reborns = [
            [],
            None,
            [1.0, 2.0, 3.0],
            [1.0, float("nan"), 3.0, 0.0],
            [1.0, float("inf"), 3.0, 0.0],
            [True, 2.0, 3.0, 0.0],
            "bad",
        ]
        for bad in bad_reborns:
            with self.subTest(fallRebornPos=bad):
                with patch.object(self.gate, "game_table", return_value={"100201": {"fallRebornPos": bad}}), \
                        patch.object(self.gate, "SPAWN", [8.0, 9.0, 10.0]):
                    self.assertEqual(way_back(scene), ([8.0, 9.0, 10.0], 0.0))

        # Malformed OfflineLandMineData rows fall through cleanly to SpaceData / SPAWN.
        bad_areas = [
            {"s": {"k": {"revivePosList": None, "position": [0.0, 0.0, 0.0]}}},
            {"s": {"k": {"revivePosList": [{"landminePos": [1.0, 2.0, 3.0]}]}}},
            {"s": {"k": {"revivePosList": [{"landminePos": [1.0, 2.0]}], "position": [0.0, 0.0, 0.0]}}},
            {"s": {"k": {"revivePosList": [{"landminePos": [1.0, float("nan"), 3.0]}], "position": [0.0, 0.0, 0.0]}}},
            {"s": "not_a_dict"},
        ]
        for bad_lm in bad_areas:
            with self.subTest(landmine=bad_lm):
                with patch.object(self.gate, "game_table", side_effect=lambda name: bad_lm if "LandMine" in name else {}), \
                        patch.object(self.gate, "SPAWN", [8.0, 9.0, 10.0]):
                    self.assertEqual(way_back(scene, "s", "k"), ([8.0, 9.0, 10.0], 0.0))


if __name__ == "__main__":
    unittest.main()
