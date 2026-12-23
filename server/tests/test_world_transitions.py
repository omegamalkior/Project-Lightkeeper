"""Offline map selection, per-space spawn guards, and transition persistence tests. -G"""
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
SERVER = ROOT / "server"
for entry in (str(ROOT), str(SERVER)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from progress.game import CharacterStore
from progress.world import Checkpoints
from tools.transition_check import TransitionCheck


class WorldTransitionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.path = self.root / "gate_db.json"
        self.enterContext(patch.dict(os.environ))
        for key in list(os.environ):
            if key.startswith(("DRGATE_", "LIGHTKEEPER_")):
                del os.environ[key]
        os.environ["DRGATE_DB"] = str(self.path)
        self.enterContext(patch.dict(sys.modules))
        for name in ("gate", "abilities", "characters", "combat", "enemies", "prologue", "quests", "rewards", "shops"):
            sys.modules.pop(name, None)
        import gate
        self.gate = gate

    def make_login_session(self):
        session = object.__new__(self.gate.GateSession)
        session.area_create = Mock(return_value=b"avatar1")
        session.shops = SimpleNamespace(props=Mock(return_value={}), open=Mock())
        session.enter_space = Mock()
        session.enter_dungeon = Mock()
        session.log = Mock()
        session.characters = SimpleNamespace(props=Mock(return_value={"Backpack_weaponData": {}}), ready=Mock())
        session.rewards = SimpleNamespace(props=Mock(return_value={}))
        session.combat = SimpleNamespace(props=Mock(return_value={}))
        session.quests = SimpleNamespace(props=Mock(return_value={}))
        return session

    def test_pin_override_only_row_enters_without_key_error(self):
        pins = {
            "start": {"transportSpace": 100101, "Position": [1, 2, 3]},
            "override_only": {"transportSpace": 100202, "transportPosition": [4, 5, 6, 91], "transportYaw": 1.25},
            "override_both": {"transportSpace": 100202, "Position": [0, 0, 0], "transportPosition": [7, 8, 9]},
        }
        session = SimpleNamespace(enter_space=Mock(), log=Mock())
        with patch.object(self.gate, "game_table", return_value=pins):
            self.gate.GateSession.cs_Map__InteractPin(session, None, "start")
            self.gate.GateSession.cs_Map__InteractPin(session, None, "override_only")
            self.gate.GateSession.cs_Map__InteractPin(session, None, "override_both")
        self.assertEqual(
            [c.args for c in session.enter_space.call_args_list],
            [(100101, [1, 2, 3], 0.0), (100202, [4, 5, 6], 1.25), (100202, [7, 8, 9], 0.0)],
        )
        session.log.assert_not_called()

    def test_malformed_or_unknown_pins_never_enter_space(self):
        bad_rows = {
            "missing_pos": {"transportSpace": 100202},
            "none_override": {"transportSpace": 100202, "transportPosition": None, "Position": [1, 2, 3]},
            "short_pos": {"transportSpace": 100202, "Position": [1, 2]},
            "bool_coord": {"transportSpace": 100202, "Position": [True, 2, 3]},
            "nan_coord": {"transportSpace": 100202, "Position": [1, float("nan"), 3]},
            "inf_coord": {"transportSpace": 100202, "Position": [1, float("inf"), 3]},
            "huge_coord": {"transportSpace": 100202, "Position": [1, 2, 1e39]},
            "bad_space_zero": {"transportSpace": 0, "Position": [1, 2, 3]},
            "bad_space_neg": {"transportSpace": -1, "Position": [1, 2, 3]},
            "bad_space_bool": {"transportSpace": True, "Position": [1, 2, 3]},
            "bad_space_float": {"transportSpace": 100202.0, "Position": [1, 2, 3]},
            "bad_space_overflow": {"transportSpace": 1 << 31, "Position": [1, 2, 3]},
            "bad_yaw_nan": {"transportSpace": 100202, "Position": [1, 2, 3], "transportYaw": float("nan")},
            "bad_yaw_bool": {"transportSpace": 100202, "Position": [1, 2, 3], "transportYaw": False},
            "non_dict": ["not", "a", "dict"],
        }
        session = SimpleNamespace(enter_space=Mock(), log=Mock())
        with patch.object(self.gate, "game_table", return_value=bad_rows):
            for key in [*bad_rows, "unknown", [], {}, True]:
                with self.subTest(key=key):
                    session.enter_space.reset_mock()
                    session.log.reset_mock()
                    self.gate.GateSession.cs_Map__InteractPin(session, None, key)
                    session.enter_space.assert_not_called()
                    session.log.assert_called_once()

    def test_login_spawn_defaults_to_haven_and_scopes_overrides(self):
        session = self.make_login_session()
        with patch.object(self.gate.DB, "avatars", return_value={}):
            session.avatar_login(1)
        session.enter_space.assert_called_once_with(100101, [-31.0, 6.0, 110.0], 0.0)

        os.environ["DRGATE_SPAWN"] = "1, 2, 3"
        self.assertEqual(self.gate.spawn_position(100101), [1.0, 2.0, 3.0])
        with self.assertRaises(ValueError):
            self.gate.spawn_position(100202)

        os.environ["DRGATE_SPACENO"] = "100202"
        self.assertEqual(self.gate.spawn_position(100202), [1.0, 2.0, 3.0])
        os.environ["DRGATE_SPAWN_100202"] = "4, 5, -6.5"
        self.assertEqual(self.gate.spawn_position(100202), [4.0, 5.0, -6.5])
        session.enter_space.reset_mock()
        with patch.object(self.gate.DB, "avatars", return_value={}):
            session.avatar_login(1)
        session.enter_space.assert_called_once_with(100202, [4.0, 5.0, -6.5], 0.0)

    def test_missing_or_invalid_login_spawn_skips_travel_without_fallback(self):
        session = self.make_login_session()
        os.environ["DRGATE_SPACENO"] = "100202"
        with patch.object(self.gate.DB, "avatars", return_value={}):
            session.avatar_login(1)
        session.enter_space.assert_not_called()
        session.log.assert_called_once()

        for bad in ("", "1,2", "1,2,3,4", "1,x,3", "NaN,2,3", "1,inf,3", "1,2,1e39"):
            with self.subTest(bad=bad):
                os.environ["DRGATE_SPACENO"] = "100101"
                os.environ["DRGATE_SPAWN_100101"] = bad
                session.enter_space.reset_mock()
                session.log.reset_mock()
                with patch.object(self.gate.DB, "avatars", return_value={}):
                    session.avatar_login(1)
                session.enter_space.assert_not_called()
                session.log.assert_called_once()

        del os.environ["DRGATE_SPAWN_100101"]
        for space in ("0", "-1", "bad", "2147483648"):
            with self.subTest(space=space):
                os.environ["DRGATE_SPACENO"] = space
                session.enter_space.reset_mock()
                session.log.reset_mock()
                with patch.object(self.gate.DB, "avatars", return_value={}):
                    session.avatar_login(1)
                session.enter_space.assert_not_called()
                if space == "0":
                    session.log.assert_not_called()
                else:
                    session.log.assert_called_once()

    def test_way_back_keeps_spawn_fallback(self):
        session = object.__new__(self.gate.GateSession)
        session.spaceno = 100101
        with patch.object(self.gate, "game_table", return_value={}):
            pos, yaw = session.way_back()
        self.assertEqual(pos, list(self.gate.SPAWN))
        self.assertEqual(yaw, 0.0)

    def test_prologue_login_ignores_invalid_drgate_spaceno(self):
        session = self.make_login_session()
        os.environ["DRGATE_SPACENO"] = "bad"
        avatars = {"1": {"roleid": "1", "login_step": self.gate.LOGIN_STEP_M1}}
        with patch.object(self.gate.DB, "avatars", return_value=avatars):
            session.avatar_login(1)
        session.enter_dungeon.assert_called_once_with(self.gate.PROLOGUE_M1, None)
        session.enter_space.assert_not_called()
        session.log.assert_not_called()

    def test_round_trip_with_transition_check_arrivals_and_checkpoint_restore(self):
        self.path.write_text(json.dumps({"avatars": {"11": {"roleid": "11", "name": "fixture", "level": 4}}}),
                             encoding="utf-8")
        pins = {
            "start": {"transportSpace": 100101, "Position": [1.0, 2.0, 3.0]},
            "station": {"transportSpace": 100202, "transportPosition": [4.0, 5.0, 6.0, 91.0], "transportYaw": 1.25},
            "bad": {"transportSpace": 100202},
            "home": {"transportSpace": 100101, "Position": [7.0, 8.0, 9.0]},
        }
        actor = object()
        check = TransitionCheck([100101, 100202, 100101])
        staged = []
        init_counts = []

        class Receiver:
            def __init__(self):
                self.arrived = False
                self.filled = None
                self.space_id = None
                self.logged = []
                self.events = []
                self.rewards = SimpleNamespace(new_day=lambda: self.events.append("new_day"))
                self.quests = SimpleNamespace(
                    prepare=lambda: self.events.append("quests.prepare"),
                    arrive=lambda: self.events.append("quests.arrive"),
                )
                self.enemies = SimpleNamespace(arrive=lambda: self.events.append("enemies.arrive"))
                self.combat = SimpleNamespace(arrive=lambda: self.events.append("combat.arrive"))

            def join_scripts(self):
                self.events.append("join_scripts")

            def show_people(self):
                self.events.append("show_people")

            def log(self, text):
                self.logged.append(text)

            def enter_space(self, spaceno, position, direction):
                ticket = check.entry(actor, spaceno, True, position=position)
                self.space_id = f"space-{len(staged)}"
                self.arrived = False
                staged.append((spaceno, position, direction, ticket))

        receiver = Receiver()

        def arrive(spaceno, ticket, position):
            self.assertFalse(check.line("SetSpaceChangeFinished", attempt=ticket, space=spaceno))
            confirmed = check.line("Space.OnTeleportDone", attempt=ticket, space=spaceno)
            receiver.events.clear()
            self.gate.GateSession.cs_Space__OnTeleportDone(receiver, None)
            init_counts.append(len(receiver.events))
            receiver.events.clear()
            self.gate.GateSession.cs_Space__OnTeleportDone(receiver, None)
            init_counts.append(len(receiver.events))
            if confirmed:
                db = CharacterStore(self.path)
                tracker = Checkpoints(db.profile, "11", spaceno, [0.0, 0.0, 0.0])
                with patch("progress.world.time.monotonic", side_effect=[10.0, 11.1]):
                    self.assertFalse(tracker.observe(position))
                    self.assertTrue(tracker.observe(position))
            return confirmed

        with patch.object(self.gate, "game_table", return_value=pins):
            self.gate.GateSession.cs_Map__InteractPin(receiver, None, "start")
            s0, p0, _, t0 = staged[-1]
            self.assertTrue(arrive(s0, t0, p0))

            self.gate.GateSession.cs_Map__InteractPin(receiver, None, "station")
            s1, p1, yaw1, t1 = staged[-1]
            self.assertEqual((s1, p1, yaw1), (100202, [4.0, 5.0, 6.0], 1.25))
            self.assertTrue(arrive(s1, t1, p1))

            before = self.path.read_bytes()
            self.gate.GateSession.cs_Map__InteractPin(receiver, None, "bad")
            self.assertEqual(len(staged), 2)
            self.assertEqual(len(receiver.logged), 1)
            self.assertEqual(self.path.read_bytes(), before)

            # Cancel return leg, ensure stale completion fails, then retry cleanly.
            self.gate.GateSession.cs_Map__InteractPin(receiver, None, "home")
            s2, p2, _, failed_ticket = staged[-1]
            self.assertFalse(check.line("SetSpaceChangeFinished", attempt=failed_ticket, space=s2))
            self.assertTrue(check.cancel(failed_ticket))
            self.assertFalse(check.line("Space.OnTeleportDone", attempt=failed_ticket, space=s2))
            self.assertEqual(check.confirmed, (100202, (4.0, 5.0, 6.0)))
            self.assertEqual(self.path.read_bytes(), before)

            self.gate.GateSession.cs_Map__InteractPin(receiver, None, "home")
            s3, p3, _, retry_ticket = staged[-1]
            self.assertFalse(check.line("Space.OnTeleportDone", attempt=failed_ticket, space=s3))
            self.assertTrue(arrive(s3, retry_ticket, p3))

        self.assertTrue(check.finished)
        self.assertEqual(check.confirmed, (100101, (7.0, 8.0, 9.0)))
        self.assertEqual(init_counts, [7, 0, 7, 0, 7, 0])

        saved_bytes = self.path.read_bytes()
        for _ in range(2):
            world = CharacterStore(self.path).profile.read("11").system("world")
            self.assertEqual(world, {"space": 100101, "positions": {"100101": [7.0, 8.0, 9.0], "100202": [4.0, 5.0, 6.0]}})
        self.assertEqual(self.path.read_bytes(), saved_bytes)

    def test_create_character_handles_override_only_and_malformed_pins(self):
        session = object.__new__(self.gate.GateSession)
        session.spaceno = 100202
        session.space_id = "space-100202"
        session.guids = {b"avatar1": 1}
        session.in_space = {}
        session.people = set()
        captured = []

        def fake_create_in_space(cls, props, pos):
            captured.append((cls, props["rotation"], pos))
            eid = f"npc-{len(captured)}".encode()
            session.guids[eid] = 100 + len(captured)
            session.in_space[eid] = b"msg"
            return eid

        session.create_in_space = fake_create_in_space
        tables = {
            "BasePrefab/NpcPrefab": {"n_custom": {"Property": {}, "Conf": {"loopAnim": "idle"}}},
            "DestinationMapData": {
                "override_only": {"transportSpace": 100202, "transportPosition": [10.0, 0.0, 0.0]},
                "malformed_missing": {"transportSpace": 100202},
                "malformed_short": {"transportSpace": 100202, "Position": [1.0, 2.0]},
                "malformed_nan": {"transportSpace": 100202, "Position": [1.0, float("nan"), 3.0]},
                "non_dict": ["bad"],
            },
            "VendorItem": {},
        }
        npc = {"prefabID": "n_custom", "position": [0.0, 0.0, 0.0], "etsName": "s1", "entityKey": "k1", "mapDataID": "non_dict"}
        with patch.object(self.gate.combat, "table", side_effect=lambda name: tables.get(name, {})):
            eid = session.create_character(npc)
        self.assertIsNotNone(eid)
        self.assertIn(eid, session.people)
        self.assertAlmostEqual(captured[0][1][1], 90.0, places=5)

        # Normal row with both Position and transportPosition preserves upstream Position facing.
        tables["DestinationMapData"] = {
            "both": {"transportSpace": 100202, "Position": [0.0, 0.0, 10.0], "transportPosition": [10.0, 0.0, 0.0]},
        }
        with patch.object(self.gate.combat, "table", side_effect=lambda name: tables.get(name, {})):
            session.create_character(npc)
        self.assertAlmostEqual(captured[1][1][1], 0.0, places=5)

    def test_enter_space_clears_departed_guids_and_people_without_scripts(self):
        session = object.__new__(self.gate.GateSession)
        session.entity_id, session.avatar_id = b"acct", b"avatar1"
        session.guids = {b"acct": 1, b"avatar1": 2}
        session.in_space = {}
        session.scripts, session.people = [], set()
        session.enemies = SimpleNamespace(leave=Mock())
        session.rewards = SimpleNamespace(ground={}, remove=Mock())
        session.call = Mock()
        session.entity_call = Mock()
        session.set_props = Mock()

        for step in range(25):
            session.enter_space(100101 if step % 2 == 0 else 100202, [1.0, 2.0, 3.0], 0.0)
            self.assertEqual(set(session.guids), {b"acct", b"avatar1"})
            self.assertEqual(session.people, set())
            for j in range(5):
                eid = session.create_in_space("Npc", {}, (float(j), 0.0, 0.0))
                session.people.add(eid)
            self.assertEqual(len(session.guids), 7)
            self.assertEqual(len(session.people), 5)

        session.enter_space(100101, [-31.0, 6.0, 110.0], 0.0)
        self.assertEqual(set(session.guids), {b"acct", b"avatar1"})
        self.assertEqual(session.in_space, {})
        self.assertEqual(session.people, set())
        session.set_props.assert_not_called()

    def test_show_people_matches_space_scripts_and_excludes_quest_doubles(self):
        session = object.__new__(self.gate.GateSession)
        session.spaceno = 100101
        session.quests = SimpleNamespace(doubles=lambda: {"n_busy"})
        created = []
        session.create_character = lambda npc: created.append(npc["entityKey"])
        tables = {
            "SpaceData": {"100101": {"serverSpaceEvents": ["s1", "s2", "s1"]}},
            "Ets2Data/NpcEtsExportData": {
                "1": {"etsName": "s1", "prefabID": "n_ok", "entityKey": "k1"},
                "2": {"etsName": "s2", "prefabID": "n_busy", "entityKey": "k2"},
                "3": {"etsName": "s3", "prefabID": "n_other", "entityKey": "k3"},
            },
        }
        with patch.object(self.gate, "game_table", side_effect=lambda name: tables.get(name, {})):
            session.show_people()
        self.assertEqual(created, ["k1"])


if __name__ == "__main__":
    unittest.main()
