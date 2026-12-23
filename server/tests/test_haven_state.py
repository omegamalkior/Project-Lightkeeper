"""Synthetic handoff checks. Requires neither a loader nor a local game archive."""
from pathlib import Path
from types import SimpleNamespace as Obj
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import haven_state as state


class HavenChecks(unittest.TestCase):
    def setUp(self):
        self.trial = Obj(steps=("one", "two"), conversations=(("line",), ()),
                         points=(Obj(xyz=(1, 2, 3), radius=1), Obj(xyz=(5, 6, 7), radius=1)),
                         reward=20, target=30, key="demo")
        self.done = dict(step=2, position=[5, 6, 7], unlocked=20, equipped=True, target=30)
        self.data = dict(avatars={"11": {}, "22": {}},
                         local_missions={"11": {"demo": self.done}, "22": {"demo": self.done.copy()}})

    def test_switch_before_equipment_lookup(self):
        slots = {10: "starter", 20: "ally"}
        def select():
            return slots[state.login_character(self.trial, self.done, 10)]

        self.assertEqual(select(), "ally")
        self.done["equipped"] = False
        self.assertEqual(select(), "starter")
        self.assertEqual(state.login_character(self.trial, {}, 10), 10)

    def view(self, *, old=False, changed=None, overrides=None, empty=False):
        data = dict(avatar=dict(roleid="11", prefabID="p", showedSeasonID=3),
                    play={"character": 17}, missions={"demo": self.done},
                    equipment={"primary": {"17": "first", "20": "second"}})

        def saved(snapshot, selected):
            return dict(uid=11, charid="p", level=7, Reliquary_nowReliquaryID=selected,
                        Role_roleID=f"h{selected}")

        def public(snapshot, selected):
            if old:
                return dict(uid=11, charid="p", level=1, Reliquary_nowReliquaryID=10)
            row = dict(saved(snapshot, selected), level=1, cards_for=selected,
                       Season_seasonID=6, Season_showedSeasonID=3)
            row.update(changed or {})
            return row

        def cards(role, selected):
            self.assertEqual(role, "11")
            return {"cards_for": selected}

        def lookup(reader, role, selected):
            return reader.data["equipment_v1"][role]["primary"].get(str(selected))

        if empty:
            del data["equipment"]["primary"]["20"]
        return state.character_view(Obj(system=data.__getitem__), self.trial, 10,
                                    public_fields=public, saved_fields=saved,
                                    loadout=None if old else cards, primary_weapon=lookup,
                                    overrides=overrides)

    def test_stale_cards_and_no_primary_cannot_borrow_a_different_slot(self):
        fields, weapon = self.view(changed={"cards_for": 17}, empty=True)
        self.assertEqual((fields["Role_roleID"], fields["cards_for"]), ("h20", 20))
        self.assertIsNone(weapon)

    def test_selection_precedes_card_and_inventory_lookups(self):
        for equipped, selected, slot in ((True, 20, "second"), (False, 17, "first")):
            with self.subTest(equipped=equipped):
                self.done["equipped"] = equipped
                fields, weapon = self.view()
                self.assertEqual((fields["Role_roleID"], fields["cards_for"], weapon),
                                 (f"h{selected}", selected, slot))
                self.assertEqual((fields["Season_seasonID"], fields["Season_showedSeasonID"],
                                  fields["level"]), (6, 3, 7))
                old, legacy_weapon = self.view(old=True)
                self.assertEqual((old["Reliquary_nowReliquaryID"], legacy_weapon), (selected, slot))
                self.assertNotIn("Season_seasonID", old)

    def test_cross_role_or_stale_loadout_cannot_be_joined(self):
        for change in ({"uid": 22}, {"charid": "q"}, {"Role_roleID": "h17"},
                       {"Reliquary_nowReliquaryID": True}, {"Season_showedSeasonID": 0},
                       {"Season_seasonID": False}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.view(changed=change)
        for change in ({"uid": True}, {"cards_for": 17}, {"Role_roleID": "h17"},
                       {"Season_seasonID": None}):
            with self.subTest(override=change), self.assertRaises(ValueError):
                self.view(overrides=change)
        fields, _ = self.view(overrides={"Season_seasonID": 8})
        self.assertEqual(fields["Season_seasonID"], 8)

    def test_legacy_credit_completes_only_the_paid_row_without_mutating_input(self):
        player = {"name": "old", "region": 4, "lastOnline": 97,
                  "pub_info": {"name": "kept", "extra": "custom"}}
        self.data["avatars"]["11"] = player

        def credit(data, role, event, amount):
            if "paid" in data:
                return data
            self.assertEqual((role, event, amount), ("11", "mission:demo", 27))
            new = dict(player, pub_info=dict(player["pub_info"], teamLevel=2))
            return dict(data, avatars={**data["avatars"], role: new}, paid=True)

        changed = state.settle(self.data, self.trial, credit, 27, roleid=11)
        self.assertEqual(changed["avatars"]["11"]["pub_info"],
                         dict(name="kept", region=4, teamLevel=2, extra="custom", lastOnline=97))
        self.assertEqual(player["pub_info"], {"name": "kept", "extra": "custom"})
        self.assertEqual(changed["avatars"]["22"], {})
        self.assertIs(state.settle(changed, self.trial, credit, 999, roleid=11), changed)

    def current_view(self, *, play=None, role="h17", bad=None, primary=("mine", 33),
                     slot="mine", definition=33, reader=True):
        avatar = dict(roleid="11", prefabID="base")
        if role is not None:
            avatar["role"] = role
        equipment = dict(primary={"17": slot}, weapons={slot: definition})
        snapshot = dict(avatar=avatar, play=play or {}, equipment=equipment, missions={})

        def saved(snap, chosen):
            return dict(uid=11, charid="base", bodyType=0, Role_roleID=f"h{chosen}",
                        Reliquary_nowReliquaryID=chosen)

        def public(snap, chosen):
            roles = {name: dict(roleId=name, equips={"kinetic": slot})
                     for name, slot in (("h10", "spare"), ("h17", "mine"))}
            view = dict(saved(snap, chosen), charid="alternate" if chosen == 17 else "base",
                        bodyType=1, Role_roleData=roles,
                        Backpack_weaponData={"mine": {"weaponID": 33, "level": 8},
                                             "spare": {"weaponID": 55}})
            if bad:
                bad(view)
            return view

        return state.character_view(Obj(system=snapshot.__getitem__), self.trial, 10,
                                    public_fields=public, saved_fields=saved,
                                    loadout=Mock(side_effect=AssertionError("replaced roster")),
                                    primary_weapon=(lambda db, owner, chosen: primary) if reader else None,
                                    known_characters={"h10", "h17"})

    def test_current_selection_keeps_other_characters_and_weapon_upgrades(self):
        row, weapon = self.current_view(primary=("mine", 33))
        self.assertEqual((row["Role_roleID"], row["charid"], row["bodyType"]),
                         ("h17", "alternate", 1))
        self.assertEqual(set(row["Role_roleData"]), {"h10", "h17"})
        self.assertEqual(row["Equip_weaponUid"], {"kinetic": "mine"})
        self.assertEqual(row["Backpack_weaponData"]["mine"]["level"], 8)
        self.assertEqual(weapon, ("mine", 33))

    def test_inconsistent_saved_slots_or_owners_are_rejected(self):
        for args in (dict(role="x17"), dict(role="h017"), dict(primary=None),
                     dict(primary=("mine", 34)), dict(primary=("spare", 55)),
                     dict(primary=("missing", 33)), dict(primary=("mine", True)),
                     dict(bad=lambda view: view["Backpack_weaponData"].pop("mine")),
                     dict(bad=lambda view: view["Role_roleData"]["h17"].update(roleId="h10")),
                     dict(bad=lambda view: view.update(Equip_weaponUid={"kinetic": "spare"}))):
            with self.subTest(fields=list(args)), self.assertRaises(ValueError):
                self.current_view(**args)

    def test_inventory_copies_are_not_display_weapon_ids(self):
        for slot in ("earned", "mine"):
            with self.subTest(slot=slot):
                row, weapon = self.current_view(slot=slot, definition=77, primary=(slot, 77))
                self.assertEqual(weapon, (slot, 77))
                self.assertEqual(row["Equip_weaponUid"]["kinetic"], "mine")
                self.assertEqual(row["Backpack_weaponData"]["mine"]["weaponID"], 33)
        self.assertIsNone(self.current_view(reader=False)[1])

    def test_saved_play_choice_only_fills_a_missing_native_role(self):
        row, weapon = self.current_view(play={"character": 10})
        self.assertEqual((row["Role_roleID"], weapon), ("h17", ("mine", 33)))
        row, weapon = self.current_view(role=None, play={"character": 17})
        self.assertEqual((row["Role_roleID"], weapon), ("h17", ("mine", 33)))
        row, weapon = self.current_view(role=None, play={"character": 49}, primary=None)
        self.assertEqual((row["Role_roleID"], weapon), ("h10", None))

    def test_credit_starts_from_the_existing_balance_and_publishes_both_views(self):
        def award(data, role, event, amount):
            avatar, team = data["avatars"][role], data["team_progress"][role]
            self.assertEqual((avatar["pub_info"]["teamLevel"], team["xp"]), (3, 88))
            avatar = dict(avatar, pub_info=dict(avatar["pub_info"], teamLevel=4))
            return dict(data, avatars={**data["avatars"], role: avatar},
                        team_progress={role: dict(team, xp=15, receipts={event: amount})})

        for info in ({}, {"teamLevel": 1}, {"teamLevel": 3}):
            original = dict(teamLevel=3, teamExp=88, pub_info=info)
            self.data["avatars"]["11"] = original
            result = state.settle(self.data, self.trial, award, 27, roleid=11)
            row = result["avatars"]["11"]
            self.assertEqual((row["teamLevel"], row["teamExp"], row["pub_info"]["teamLevel"]),
                             (4, 15, 4))
            self.assertEqual(original, dict(teamLevel=3, teamExp=88, pub_info=info))
            self.assertNotIn("team_progress", self.data)

    def test_conflicting_progress_cannot_silently_reset_the_player(self):
        self.data["avatars"]["11"] = dict(teamLevel=3, teamExp=88, pub_info={"teamLevel": 3})
        self.data["team_progress"] = {"11": {"xp": 80, "xp_per_level": 100, "receipts": {}}}
        with self.assertRaises(ValueError):
            state.settle(self.data, self.trial, Mock(return_value={}), 27, roleid=11)
        self.assertEqual(self.data["team_progress"]["11"]["xp"], 80)

    def test_checkpoint_copy_does_not_edit_the_save(self):
        saved = {"step": 0, "line": 1, "position": [1, 2, 3]}
        read = state.checkpoint(self.trial, saved)
        read["position"][0] = 9
        self.assertEqual(saved["position"][0], 1)

    def test_legacy_missing_target_uses_known_definition_only(self):
        grant = Mock(return_value=self.data)
        del self.done["target"]
        state.settle(self.data, self.trial, grant, 100, roleid=11)
        grant.assert_called_once_with(self.data, "11", "mission:demo", 100)
        self.assertNotIn("target", self.done)
        grant.reset_mock()
        state.settle(self.data, None, grant, 100)
        self.data["local_missions"]["11"] = {"unknown": self.done}
        state.settle(self.data, self.trial, grant, 100, roleid=11)
        grant.assert_not_called()

    def test_reject_invalid_records_consistently(self):
        grant = Mock()
        for update in (dict(step=1, position=[1, 2, 3]), dict(step=True), dict(step=3),
                       dict(equipped=1), dict(line=1), dict(unlocked=21), dict(unlocked=20.0),
                       dict(target=31), dict(target=30.0), dict(position=[1, 2, 3]),
                       dict(position=[5, 6, True]), dict(position=[5, 6, 10**400]),
                       dict(position=[5, 6, float("nan")])):
            with self.subTest(change=update):
                bad = {**self.done, **update}
                self.data["local_missions"]["11"]["demo"] = bad
                with self.assertRaises(ValueError):
                    state.login_character(self.trial, bad, 10)
                self.assertIs(state.settle(self.data, self.trial, grant, 100, roleid=11), self.data)
        grant.assert_not_called()

    def test_definition_and_checkpoint_are_required(self):
        for bad in ({"line": 0}, {"step": 0, "position": [1, 2, 3]}, {"step": 0, "line": 0}):
            with self.assertRaises(ValueError):
                state.checkpoint(self.trial, bad)
        self.assertEqual(state.checkpoint(self.trial, {"step": 0}), {"step": 0})
        for update in (dict(key=""), dict(steps=()), dict(target=0), dict(reward=True),
                       dict(points=()), dict(conversations=())):
            definition = Obj(**{**vars(self.trial), **update})
            with self.assertRaises(ValueError):
                state.checkpoint(definition, self.done)
        self.trial.points[-1].radius = float("nan")
        with self.assertRaises(ValueError):
            state.checkpoint(self.trial, self.done)

    def test_one_action_per_prompt(self):
        session = Mock()
        session.progress.return_value = {"step": 0}
        self.assertFalse(state.confirm(session, self.trial, 1))
        session.interact.assert_not_called()
        state.confirm(session, self.trial, 0)
        session.interact.assert_called_once_with(0, read_line=True)
        session.equip.assert_not_called()
        session.progress.return_value = self.done
        state.confirm(session, self.trial, 2)
        session.equip.assert_called_once_with(False)
        self.assertEqual(session.interact.call_count, 1)


if __name__ == "__main__":
    unittest.main()
