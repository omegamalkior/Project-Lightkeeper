"""Offline regression for the Haven override with optional equipment. -AA"""
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mission import session_class


class Capture:
    def area_create(self, cls, props):
        return props, getattr(self, "primary_weapon", None)


class RosterWeaponTest(unittest.TestCase):
    def setUp(self):
        self.db = SimpleNamespace()
        gate = SimpleNamespace(GateSession=Capture, DB=self.db)
        self.session = session_class(gate, SimpleNamespace(reward=22))()
        self.session.role = "7"
        self.session.progress = lambda: {"equipped": True, "unlocked": 22}
        self.initial = {"Reliquary_nowReliquaryID": 11}

    def test_final_character_at_creation(self):
        for selected in (("second", 2), None):
            with self.subTest(selected=selected):
                self.session.primary_weapon = ("first", 1)
                self.db.primary_weapon = Mock(return_value=selected)
                props, weapon = self.session.area_create("PlayerAvatar", self.initial)
                self.assertEqual(props, {"Reliquary_nowReliquaryID": 22})
                self.assertEqual(weapon, selected)
                self.db.primary_weapon.assert_called_once_with("7", 22)
                self.assertEqual(self.initial["Reliquary_nowReliquaryID"], 11)

    def test_no_equipment_extension(self):
        props, _ = self.session.area_create("PlayerAvatar", self.initial)
        self.assertEqual(props["Reliquary_nowReliquaryID"], 22)
        self.assertFalse(hasattr(self.session, "primary_weapon"))

    def test_non_avatar_and_unequipped_leave_loadout_alone(self):
        self.db.primary_weapon = Mock()
        self.session.primary_weapon = ("first", 1)
        self.session.area_create("Other", {})
        self.session.progress = lambda: {"equipped": False, "unlocked": 22}
        props, weapon = self.session.area_create("PlayerAvatar", self.initial)
        self.assertEqual((props, weapon), (self.initial, ("first", 1)))
        self.db.primary_weapon.assert_not_called()

    def test_mismatched_avatar_is_rejected_before_weapon_lookup(self):
        self.db.primary_weapon = Mock()
        with self.assertRaisesRegex(ValueError, "selected role"):
            self.session.area_create("PlayerAvatar", dict(self.initial, uid=8))
        self.db.primary_weapon.assert_not_called()


class RosterAssemblyTest(unittest.TestCase):
    """The native builder chooses the character once, before constructing all cards. -A"""
    def setUp(self):
        clean = patch.dict(os.environ, DRGATE_RELIQUARY="")
        clean.start()
        self.addCleanup(clean.stop)
        self.avatars = {"11": {}, "22": {"role": "h41"}}
        self.saved = {"11": 42, "22": 43}
        self.weapons = {("11", 41): ("first", 411), ("11", 42): ("earned", 427),
                        ("22", 41): ("other", 419)}
        self.db = SimpleNamespace(
            avatars=lambda: self.avatars,
            primary_weapon=lambda uid, hero: self.weapons.get((uid, hero)),
            profile=SimpleNamespace(read=lambda uid: SimpleNamespace(
                system=lambda key: {"character": self.saved[uid]})))

        class Builder:
            fail = False

            def __init__(self):
                self.characters = SimpleNamespace()

            def avatar_login(actor, uid):
                actor.avatar = self.avatars[str(uid)]
                role = "h41" if actor.avatar.get("login_step") == 10 else actor.avatar.get("role", "h41")
                if os.environ.get("DRGATE_RELIQUARY"):
                    role = "h" + os.environ["DRGATE_RELIQUARY"]
                if actor.fail:
                    raise RuntimeError("assembly failed")
                actor.characters.role = role
                actor.props = dict(uid=uid, Role_roleID=role, Reliquary_nowReliquaryID=int(role[1:]),
                                   Role_roleData={"h41": {}, "h42": {}, "h43": {}}, slots_for=role)
                actor.result = actor.area_create("PlayerAvatar", actor.props)

            def area_create(actor, cls, props):
                actor.at_create = actor.avatar.copy()
                return props

        gate = SimpleNamespace(GateSession=Builder, DB=self.db, LOGIN_STEP_M1=10,
                               characters=SimpleNamespace(everybody=lambda: {"h41", "h42", "h43"}))
        self.session = session_class(gate, SimpleNamespace(reward=43, steps=(1,)))()
        self.record = {}
        self.session.progress = lambda: self.record

    def assemble(self, uid):
        self.session.avatar_login(uid)
        return self.session.result

    def test_reward_precedes_assembly_and_preserves_native_selection(self):
        self.record.update(equipped=True, unlocked=43)
        for uid in (11, 22):
            with self.subTest(uid=uid):
                original = self.avatars[str(uid)].copy()
                result = self.assemble(uid)
                self.assertIs(result, self.session.props)
                self.assertEqual((result["Role_roleID"], result["Reliquary_nowReliquaryID"],
                                  result["slots_for"]), ("h43", 43, "h43"))
                self.assertEqual(len(result["Role_roleData"]), 3)
                self.assertEqual(self.session.at_create, original)
                self.assertEqual(self.avatars[str(uid)], original)
                self.assertIsNone(self.session.primary_weapon)

    def test_live_choice_and_role_specific_inventory(self):
        self.assertEqual(self.assemble(11)["Role_roleID"], "h42")
        self.assertEqual(self.session.primary_weapon, ("earned", 427))
        self.session.characters.role = "h41"
        self.assertEqual(self.session.primary_weapon, ("first", 411))
        self.session.characters.role = "h42"
        self.assertEqual(self.session.primary_weapon, ("earned", 427))
        self.assertEqual(self.assemble(22)["Role_roleID"], "h41")
        self.assertEqual(self.session.primary_weapon, ("other", 419))
        self.assertEqual(self.avatars, {"11": {}, "22": {"role": "h41"}})

    def test_forced_and_intro_choices(self):
        self.record.update(equipped=True, unlocked=43)
        with patch.dict(os.environ, DRGATE_RELIQUARY="42"):
            result = self.assemble(11)
            self.assertEqual(result["Reliquary_nowReliquaryID"], 42)
            self.assertEqual(self.session.primary_weapon, ("earned", 427))
        self.avatars["11"]["login_step"] = 10
        self.assertEqual(self.assemble(11)["Role_roleID"], "h41")
        self.assertIsNone(self.session.primary_weapon)

    def test_unknown_character_is_not_added(self):
        for value in (49, "42", True, None):
            with self.subTest(value=value):
                self.saved["11"] = value
                self.assertEqual(self.assemble(11)["Role_roleID"], "h41")
                self.assertEqual(self.avatars["11"], {})

    def test_native_builder_without_equipment_extension(self):
        del self.db.primary_weapon
        self.assertEqual(self.assemble(11)["Role_roleID"], "h42")
        self.assertIsNone(self.session.primary_weapon)

    def test_failed_second_assembly_cannot_mix_roles(self):
        self.session.avatar_login(11)
        self.db.primary_weapon = Mock()
        self.session.fail = True
        with self.assertRaisesRegex(RuntimeError, "assembly failed"):
            self.session.avatar_login(22)
        self.assertIsNone(self.session.primary_weapon)
        self.db.primary_weapon.assert_not_called()

    def test_failed_assembly_restores_both_kinds_of_record(self):
        self.record.update(equipped=True, unlocked=43)
        self.session.fail = True
        for uid in (11, 22):
            with self.assertRaisesRegex(RuntimeError, "assembly failed"):
                self.session.avatar_login(uid)
            self.assertEqual(self.avatars, {"11": {}, "22": {"role": "h41"}})


if __name__ == "__main__":
    unittest.main()
