"""Real progress backend, legacy gate files and synthetic gameplay records."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from progress import Conflict, InvalidSave
from progress.checkpoint import save_checkpoint, set_reward_equipped
from progress.game import CharacterStore, GameProfile, METADATA
from progress.world import Checkpoints


def mission():
    points = [SimpleNamespace(xyz=(1, 2, 3), radius=1), SimpleNamespace(xyz=(4, 5, 6), radius=1)]
    return SimpleNamespace(key="demo", steps=(1, 2), points=points, conversations=((), (1, 2)),
                           reward=20, target=90)


PARTIAL = {"step": 1, "position": [1, 2, 3]}
FINAL = dict(step=2, position=[4, 5, 6], unlocked=20, equipped=True, target=90)


class GameProfileTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.file = self.folder / "characters.json"
        self.enterContext(patch.dict(os.environ, DRGATE_DB=str(self.file), DRGATE_TEAM_XP_PER_LEVEL="100",
                                    DRGATE_MISSION_XP="100", DRGATE_TEAM_XP_CURVE=""))
        self.legacy = {"avatars": {"11": {"roleid": "11", "level": 4, "name": "one"}},
                       "unrelated": {"opaque": [11, False]}}
        self.file.write_text(json.dumps(self.legacy), encoding="utf8")
        self.before = self.file.read_bytes()
        self.db = CharacterStore(self.file)
        self.quest = mission()

    def reopen(self):
        return CharacterStore(self.file)

    def test_legacy_reads_are_lazy_and_first_write_keeps_original(self):
        self.assertEqual(self.db.profile.read(11).system("avatar")["level"], 4)
        self.assertFalse(self.db.save())
        self.assertEqual(self.before, self.file.read_bytes())
        self.assertFalse(Path(str(self.file) + ".previous").exists())
        self.db.add_avatar({"roleid": "22"})
        raw = json.loads(self.file.read_bytes())
        self.assertEqual(raw["unrelated"], self.legacy["unrelated"])
        self.assertEqual(raw["avatars"]["11"], self.legacy["avatars"]["11"])
        self.assertEqual(set(raw[METADATA]["roles"]), {"11", "22"})
        self.assertEqual(self.before, Path(str(self.file) + ".previous").read_bytes())
        self.assertFalse((self.folder / "lightkeeper-progress.json").exists())

    def test_item_only_inventory_stays_read_only_until_first_equipment_change(self):
        items = {"sample": 2}
        self.legacy["equipment_v1"] = {"11": {"items": items, "extra": 3}}
        before = json.dumps(self.legacy).encode()
        self.file.write_bytes(before)
        db = self.reopen()
        self.assertIsNone(db.primary_weapon(11, 9))
        with self.assertRaises(InvalidSave):
            db.equip_primary(11, 9, "absent")
        self.assertEqual(self.file.read_bytes(), before)
        self.assertTrue(db.grant_and_equip_primary(11, 9, "first", 55))
        self.assertEqual(self.reopen().data["equipment_v1"]["11"],
                         {"items": items, "extra": 3, "weapons": {"first": 55}, "primary": {"9": "first"}})

    def test_item_only_inventory_never_masks_a_partial_or_invalid_weapon_map(self):
        for state in ({"items": {}, "weapons": {}}, {"items": {}, "primary": {}},
                      {"items": [], "primary": None}, {"items": {"a": -1}}, {"items": {"a": True}}, {}):
            with self.subTest(state=state):
                self.legacy["equipment_v1"] = {"11": state}
                before = json.dumps(self.legacy).encode()
                self.file.write_bytes(before)
                with self.assertRaises(InvalidSave):
                    self.reopen()
                self.assertEqual(self.file.read_bytes(), before)

    def test_equipment_callback_returns_a_reusable_snapshot_and_exact_previous_generation(self):
        self.db.grant_and_equip_primary(11, 9, "a", 10)
        self.db.grant_and_equip_primary(11, 9, "b", 10)
        self.db.award_team_xp(11, "first", 50)
        raw = self.file.read_bytes()
        proposal = json.loads(raw)
        for choice in ("a", "b"):
            revision = self.db.profile.revision
            proposal["equipment_v1"]["11"]["primary"]["9"] = choice
            prior = raw
            raw = self.db.commit_equipment(str(self.file), prior, proposal)
            self.assertEqual(json.loads(raw), proposal)
            self.assertEqual(self.file.read_bytes(), raw)
            self.assertEqual(self.reopen().primary_weapon(11, 9), (choice, 10))
            self.assertEqual(self.db.profile.revision, revision + 1)
            self.assertEqual(self.db.commit_equipment(self.file, raw, proposal), raw)
            recovered = GameProfile.recover_to(self.file, self.folder / (choice + ".json"))
            self.assertEqual(recovered.path.read_bytes(), prior)
            self.assertEqual(recovered.read(11).system("team")["xp"], 50)

    def test_equipment_callback_does_not_publish_failed_or_stale_updates(self):
        proposed = json.loads(self.before)
        proposed["equipment_v1"] = {"11": {"weapons": {"new": 1}, "primary": {"9": "new"}}}
        with patch.object(os, "replace", side_effect=OSError("blocked")), self.assertRaises(OSError):
            self.db.commit_equipment(self.file, self.before, proposed)
        self.assertEqual(self.file.read_bytes(), self.before)
        self.assertNotIn(METADATA, proposed)
        self.assertIsNone(self.db.primary_weapon(11, 9))
        raw = self.db.commit_equipment(self.file, self.before, proposed)
        self.assertEqual(proposed[METADATA]["revision"], 1)
        stale = self.reopen()
        self.db.award_team_xp(11, "newer", 12)
        paid = self.file.read_bytes()
        for db in (self.db, stale):
            with self.assertRaises(Conflict):
                db.commit_equipment(self.file, raw, proposed)
        self.assertEqual(self.file.read_bytes(), paid)

    def test_equipment_callback_keeps_ownership_and_unrelated_state(self):
        self.db.grant_and_equip_primary(11, 9, "owned", 1)
        before = self.file.read_bytes()
        with self.assertRaises(InvalidSave):
            self.db.commit_equipment(self.folder / "other.json", before, json.loads(before))
        for change in ("drop", "level", "metadata", "type"):
            with self.subTest(change=change):
                proposal = json.loads(before)
                if change == "drop":
                    proposal["equipment_v1"]["11"] = {"weapons": {}, "primary": {}}
                elif change == "level":
                    proposal["avatars"]["11"]["level"] = 77
                elif change == "metadata":
                    del proposal[METADATA]
                else:
                    proposal["equipment_v1"]["11"]["weapons"]["owned"] = True
                with self.assertRaises(InvalidSave):
                    self.db.commit_equipment(self.file, before, proposal)
                self.assertEqual(self.file.read_bytes(), before)

    def test_equipment_handler_cannot_erase_newer_claims_or_reselect_old_copy(self):
        stale = self.reopen()
        self.db.award_team_xp(11, "demo", 55)
        with self.assertRaises(Conflict):
            stale.grant_and_equip_primary(11, 108, "a", 101)
        fresh = self.reopen()
        fresh.grant_and_equip_primary(11, 108, "a", 101)
        fresh.grant_and_equip_primary(11, 108, "b", 102)
        self.assertFalse(fresh.grant_and_equip_primary(11, 108, "a", 101))
        self.assertEqual(self.reopen().primary_weapon(11, 108), ("b", 102))
        self.assertEqual(self.reopen().profile.read(11).system("team")["receipts"], {"demo": 55})
        self.assertTrue(fresh.equip_primary(11, 108, "a"))
        self.assertEqual(self.reopen().primary_weapon(11, 108), ("a", 101))

    def test_one_writer_for_new_and_legacy_callbacks(self):
        def update(draft):
            draft.system("avatar")["level"] = 7
            draft.character(9)["extension"] = {"step": 3}
            draft.settings["captions"] = True
            return True

        def legacy_update(game):
            game["avatars"]["11"]["legacy_flag"] = True
            return True

        self.db.profile.apply_once(11, "example", "complete", update)
        self.db.transact(legacy_update)
        self.db.add_avatar({"roleid": "22"})
        reopened = self.reopen()
        view = reopened.profile.read(11)
        self.assertEqual(view.system("avatar")["level"], 7)
        self.assertTrue(view.system("avatar")["legacy_flag"])
        self.assertTrue(view.claimed("example", "complete"))
        self.assertEqual(view.character(9)["extension"], {"step": 3})
        self.assertTrue(reopened.profile.read(22).settings["captions"])
        self.assertEqual(reopened.profile.read(22).character(9), {})
        self.assertFalse(reopened.profile.apply_once(11, "example", "complete", update))
        self.assertNotIn("avatar", json.loads(self.file.read_bytes())[METADATA]["roles"]["11"]["systems"])

    def test_role_collision_and_stale_callbacks(self):
        other = self.reopen()
        self.db.add_avatar({"roleid": "22"})
        with self.assertRaises(Conflict):
            other.award_team_xp(11, "example", 40)
        with self.assertRaises(Conflict):
            other.transact(lambda game: True)
        with self.assertRaises(ValueError):
            self.db.add_avatar({"roleid": "11"})
        with self.assertRaises(KeyError):
            self.db.profile.transact("unknown", lambda draft: True)
        self.assertEqual(self.reopen().profile.roles(), ("11", "22"))
        self.assertNotIn("team_progress", self.reopen().data)

    def test_legacy_editor_can_save_the_same_avatar_repeatedly(self):
        avatar = self.db.avatars()["11"]
        for level in (7, 1, 6):
            avatar["level"] = level
            self.assertTrue(self.db.save())
            self.assertEqual(self.reopen().avatars()["11"]["level"], level)
            self.assertEqual(self.db.data, json.loads(self.file.read_bytes()))
        self.assertFalse(self.db.save())
        with patch.object(os, "replace", side_effect=OSError("write failed")):
            avatar["level"] = 8
            with self.assertRaises(OSError):
                self.db.save()
        self.assertEqual(self.db.data, json.loads(self.file.read_bytes()))
        self.assertEqual(self.db.avatars()["11"]["level"], 6)
        self.assertEqual(avatar["level"], 6)

    def test_legacy_editor_observes_another_producer_and_a_refresh(self):
        roster = self.db.avatars()
        avatar = roster["11"]
        self.db.award_team_xp(11, "other", 100)
        self.assertEqual(avatar["pub_info"]["teamLevel"], 2)
        avatar["level"] = 9
        self.assertTrue(self.db.save())
        self.assertEqual(self.reopen().avatars()["11"]["level"], 9)
        other = self.reopen()
        other.add_avatar({"roleid": "22"})
        self.assertTrue(self.db.profile.refresh())
        self.assertIn("22", roster)
        avatar["level"] = 10
        self.assertTrue(self.db.save())
        self.assertEqual(self.reopen().avatars()["11"]["level"], 10)
        self.assertEqual(self.reopen().data["team_progress"]["11"]["receipts"], {"other": 100})

    def test_legacy_writer_cannot_replace_unified_metadata(self):
        self.db.award_team_xp(11, "event", 10)
        before = self.file.read_bytes()
        self.db.data[METADATA] = {}
        with self.assertRaises(InvalidSave):
            self.db.save()
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(self.db.data, json.loads(before))

    def test_failed_character_and_mutable_save_never_leak(self):
        with patch.object(os, "replace", side_effect=OSError("device unavailable")):
            with self.assertRaises(OSError):
                self.db.add_avatar({"roleid": "22"})
            self.db.data["avatars"]["11"]["level"] = 30
            with self.assertRaises(OSError):
                self.db.save()
        self.assertEqual(self.file.read_bytes(), self.before)
        self.assertEqual(self.db.data, self.legacy)
        self.db.add_avatar({"roleid": "33"})
        self.assertEqual(self.reopen().avatars()["11"]["level"], 4)
        self.assertEqual(self.reopen().profile.roles(), ("11", "33"))

    def test_validated_action_and_xp_share_one_replacement(self):
        self.db.save_mission(11, self.quest, {"step": 0})
        self.db.save_mission(11, self.quest, PARTIAL)
        with self.assertRaises(InvalidSave):
            self.db.save_mission(11, self.quest, dict(FINAL, step=1, position=[1, 2, 3]))
        before = self.file.read_bytes()
        real = os.replace
        # Windows can return a short TEMP path for the same file that the
        # store resolves to its long name. Intercept the writer's actual path.
        primary = self.db.profile.path
        self.assertTrue(self.file.samefile(primary))

        def fail_primary(source, target):
            if Path(target) == primary:
                raise OSError("primary blocked")
            real(source, target)

        with patch.object(os, "replace", side_effect=fail_primary), self.assertRaisesRegex(OSError, "primary blocked"):
            self.db.save_mission(11, self.quest, FINAL)
        self.assertEqual(self.file.read_bytes(), before)
        self.assertNotIn("team_progress", self.db.data)
        self.assertEqual(self.reopen().resume_mission(11, self.quest), PARTIAL)
        revision = self.db.profile.revision
        self.assertTrue(self.db.save_mission(11, self.quest, FINAL))
        self.assertEqual(self.db.profile.revision, revision + 1)
        fresh = self.reopen()
        self.assertEqual(fresh.resume_mission(11, self.quest), FINAL)
        self.assertTrue(fresh.profile.read(11).claimed("missions", self.quest.key))
        self.assertFalse(fresh.save_mission(11, self.quest, FINAL))
        self.assertTrue(set_reward_equipped(fresh.profile, 11, self.quest, False))
        self.assertFalse(self.reopen().save_mission(11, self.quest, FINAL))
        self.assertFalse(self.reopen().resume_mission(11, self.quest)["equipped"])
        self.assertEqual(self.reopen().avatars()["11"]["pub_info"]["teamLevel"], 2)
        self.assertEqual(self.reopen().data["team_progress"]["11"]["receipts"], {"mission:demo": 100})

    def test_first_mission_credit_pins_configured_costs_without_repricing_other_roles(self):
        curve = self.folder / "costs.json"
        os.environ.update(DRGATE_TEAM_XP_CURVE=str(curve), DRGATE_MISSION_XP="27")
        self.db.add_avatar({"roleid": "22"})
        self.db.award_team_xp(22, "earlier", 94)
        self.db.save_mission(11, self.quest, PARTIAL)
        before = self.file.read_bytes()
        curve.write_text("[20,0]", encoding="utf8")
        with self.assertRaises(InvalidSave):
            self.db.save_mission(11, self.quest, FINAL)
        self.assertEqual(self.file.read_bytes(), before)
        self.assertFalse(self.db.profile.read(11).claimed("missions", "demo"))
        revision = self.db.profile.revision
        curve.write_text("[20,40]", encoding="utf-8-sig")
        self.assertTrue(self.db.save_mission(11, self.quest, FINAL))
        self.assertEqual(self.db.profile.revision, revision + 1)
        self.assertEqual(self.reopen().data["team_progress"]["11"], {
            "xp": 7, "xp_per_level": 40, "xp_costs": [20, 40], "receipts": {"mission:demo": 27}})
        self.assertEqual(self.reopen().avatars()["11"]["pub_info"]["teamLevel"], 2)
        curve.unlink()
        self.assertTrue(self.reopen().save_mission(22, self.quest, FINAL, imported_claim=False))
        self.assertEqual(self.reopen().data["team_progress"]["22"]["xp"], 21)
        self.assertTrue(self.reopen().award_team_xp(11, "second", 34))
        self.assertEqual(self.reopen().data["team_progress"]["11"]["xp"], 1)

    def test_journal_only_payment_blocks_direct_credit_after_restart_for_its_role(self):
        self.db.add_avatar({"roleid": "22"})
        self.assertTrue(self.db.save_mission(11, self.quest, FINAL, imported_claim=True))
        before = self.file.read_bytes()
        for amount in (27, 300):
            self.assertFalse(self.reopen().award_team_xp(11, "mission:demo", amount))
        self.assertEqual(self.file.read_bytes(), before)
        self.assertNotIn("team_progress", self.reopen().data)
        self.assertTrue(self.reopen().award_team_xp(22, "mission:demo", 27))
        self.assertTrue(self.reopen().award_team_xp(11, "other", 3))
        self.assertEqual(self.reopen().data["team_progress"]["11"]["xp"], 3)

    def test_import_legacy_completion_with_or_without_existing_credit(self):
        for paid in (False, True):
            data = json.loads(self.before)
            record = FINAL.copy()
            del record["target"]
            data["local_missions"] = {"11": {"demo": record}}
            if paid:
                data["avatars"]["11"]["pub_info"] = {"teamLevel": 2}
                data["team_progress"] = {"11": {"xp": 0, "xp_per_level": 100,
                                                "receipts": {"mission:demo": 100}}}
            self.file.write_text(json.dumps(data), encoding="utf8")
            db = self.reopen()
            self.assertEqual(db.resume_mission(11, self.quest), FINAL)
            saved = self.file.read_bytes()
            fresh = self.reopen()
            self.assertEqual(fresh.resume_mission(11, self.quest), FINAL)
            self.assertEqual(fresh.avatars()["11"]["pub_info"]["teamLevel"], 2)
            self.assertEqual(saved, self.file.read_bytes())

    def test_unrelated_save_never_settles_an_incomplete_record(self):
        wrong = dict(FINAL, step=1, position=[1, 2, 3])
        self.db.data["local_missions"] = {"11": {"demo": wrong}}
        self.db.save()
        self.db.add_avatar({"roleid": "22"})
        self.assertNotIn("team_progress", self.reopen().data)

    def test_old_early_xp_receipt_cannot_block_a_later_valid_finish(self):
        premature = dict(FINAL, **PARTIAL)
        self.db.data["local_missions"] = {"11": {"demo": premature}}
        self.db.award_team_xp(11, "mission:demo", 100)
        old = self.file.read_bytes()
        fresh = self.reopen()
        self.assertEqual(fresh.resume_mission(11, self.quest), PARTIAL)
        self.assertEqual(Path(str(self.file) + ".previous").read_bytes(), old)
        self.assertFalse(fresh.profile.read(11).claimed("missions", "demo"))
        self.assertTrue(fresh.save_mission(11, self.quest, FINAL))
        self.assertTrue(fresh.profile.read(11).claimed("missions", "demo"))
        self.assertEqual(fresh.avatars()["11"]["pub_info"]["teamLevel"], 2)
        self.assertEqual(self.reopen().resume_mission(11, self.quest), FINAL)

    def test_early_credit_never_repairs_an_unknown_location(self):
        bad = dict(FINAL, step=1, position=[100, 100, 100])
        self.db.data["local_missions"] = {"11": {"demo": bad}}
        self.db.award_team_xp(11, "mission:demo", 100)
        before = self.file.read_bytes()
        with self.assertRaises(InvalidSave):
            self.db.resume_mission(11, self.quest)
        self.assertEqual(self.file.read_bytes(), before)

    def test_explicit_refresh_never_drops_pending_legacy_edits(self):
        other = self.reopen()
        self.db.avatars()["11"]["level"] = 15
        other.add_avatar({"roleid": "22"})
        with self.assertRaises(Conflict):
            self.db.profile.refresh()
        self.assertEqual(self.db.avatars()["11"]["level"], 15)
        self.assertEqual(self.reopen().avatars()["11"]["level"], 4)

    def test_room_objective_and_award_commit_together_across_process_exit(self):
        self.db.add_avatar({"roleid": "22"})
        self.db.grant_and_equip_primary(22, 9, "other", 55)
        self.db.save_mission(11, self.quest, PARTIAL)
        before = self.file.read_bytes()
        script = """
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from test_game_profile import CharacterStore, mission, FINAL, save_checkpoint
db = CharacterStore(sys.argv[2])
phase = sys.argv[3]
replace = os.replace
def interrupt(source, target):
    if Path(target) == db.profile.path and phase == "before":
        os._exit(72)
    replace(source, target)
    if Path(target) == db.profile.path:
        os._exit(73)
def credit(draft):
    draft.system("rooms")["demo"] = {"open": True}
    if phase == "edit":
        os._exit(71)
    draft.system("payouts")["demo"] = 1
    return True
os.replace = interrupt
save_checkpoint(db.profile, 11, mission(), FINAL, credit)
"""
        for phase, code in (("edit", 71), ("before", 72), ("after", 73)):
            with self.subTest(phase=phase):
                result = subprocess.run(
                    [sys.executable, "-IB", "-c", script, str(Path(__file__).resolve().parent),
                     str(self.file), phase], capture_output=True, text=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                self.assertEqual(result.returncode, code, result.stderr)
                db = self.reopen()
                self.assertEqual(db.primary_weapon(22, 9), ("other", 55))
                self.assertEqual(db.profile.read(22).system("rooms"), {})
                if phase != "after":
                    self.assertEqual(self.file.read_bytes(), before)
                    continue
                saved = db.profile.read(11)
                self.assertEqual(saved.system("missions")["demo"], FINAL)
                self.assertTrue(saved.system("rooms")["demo"]["open"])
                self.assertTrue(saved.claimed("missions", "demo"))
                self.assertEqual(saved.system("payouts")["demo"], 1)
                self.assertFalse(save_checkpoint(db.profile, 11, self.quest, FINAL,
                                                 lambda draft: self.fail("Duplicate award")))
        recovered = GameProfile.recover_to(self.file, self.folder / "prior.json")
        self.assertEqual(recovered.path.read_bytes(), before)

    def test_profile_and_character_file_recovery_are_the_same_generation(self):
        self.db.award_team_xp(11, "first", 60)
        previous = self.file.read_bytes()
        self.db.add_avatar({"roleid": "22"})
        self.file.write_bytes(b'{"avatars":')
        with self.assertRaises(InvalidSave):
            self.reopen()
        out = self.folder / "recovered.json"
        saved = GameProfile.recover_to(self.file, out)
        self.assertEqual(saved.roles(), ("11",))
        self.assertEqual(saved.read(11).system("team")["xp"], 60)
        self.assertEqual(out.read_bytes(), previous)
        self.assertEqual(self.file.read_bytes(), b'{"avatars":')

    def test_saved_team_costs_and_surplus_survive_restart_and_replay(self):
        self.legacy["avatars"]["11"]["pub_info"] = {"teamLevel": 1}
        team = {"xp_costs": [5, 10], "xp": 1, "xp_per_level": 5, "receipts": {"first": 1}}
        self.legacy["team_progress"] = {"11": team}
        self.file.write_text(json.dumps(self.legacy), encoding="utf8")
        db = self.reopen()
        db.add_avatar({"roleid": "22"})
        db.award_team_xp(22, "same", 12)
        for event, amount, level, xp, rate in (("same", 12, 2, 8, 10), ("cap", 2, 3, 0, None),
                                               ("extra", 15, 3, 15, None)):
            with self.subTest(event=event):
                self.assertTrue(self.reopen().award_team_xp(11, event, amount))
                before = self.file.read_bytes()
                fresh = self.reopen()
                self.assertFalse(fresh.award_team_xp(11, event, amount))
                self.assertEqual(before, self.file.read_bytes())
                self.assertEqual(fresh.avatars()["11"]["pub_info"]["teamLevel"], level)
                current = fresh.data["team_progress"]["11"]
                self.assertEqual(current["xp_costs"], [5, 10])
                self.assertEqual((current["xp"], current["xp_per_level"]), (xp, rate))
                self.assertEqual(fresh.data["team_progress"]["22"]["xp_per_level"], 100)
        fresh.save_mission(11, self.quest, PARTIAL)
        fresh.save_mission(11, self.quest, FINAL)
        self.assertEqual(self.reopen().data["team_progress"]["11"]["xp"], 115)

    def test_inconsistent_costs_cannot_be_repriced_on_load(self):
        self.legacy["avatars"]["11"]["pub_info"] = {"teamLevel": 1}
        for costs, rate in (([], None), ([True], 1), ([1], True), ([5], 6), ([1, 0], 1),
                            ([5], None), (None, 5)):
            with self.subTest(costs=costs, rate=rate):
                team = {"xp_costs": costs, "xp": 0, "xp_per_level": rate, "receipts": {}}
                self.legacy["team_progress"] = {"11": team}
                raw = json.dumps(self.legacy).encode()
                self.file.write_bytes(raw)
                with self.assertRaises(InvalidSave):
                    self.reopen()
                self.assertEqual(self.file.read_bytes(), raw)

    def test_incompatible_inputs_are_preserved(self):
        for record in ({}, {"avatars": []}, {"avatars": {"11": {"roleid": "22"}}},
                       {**self.legacy, METADATA: None},
                       {**self.legacy, METADATA: {"version": 2}},
                       {**self.legacy, "team_progress": {"22": {}}},
                       {**self.legacy, "equipment_v1": {"11": {"weapons": {}, "primary": {"9": "lost"}}}}):
            self.file.write_text(json.dumps(record), encoding="utf8")
            raw = self.file.read_bytes()
            with self.assertRaises(InvalidSave):
                self.reopen()
            self.assertEqual(self.file.read_bytes(), raw)

    def test_world_checkpoint_throttle_and_reopen(self):
        tracker = Checkpoints(self.db.profile, "11", 333, [1, 2, 3])
        with patch("progress.world.time.monotonic", side_effect=[0, .3, .8, 1.1, 1.4, 2.7, 3, 13, 14]):
            self.assertFalse(tracker.observe([5, 5, 5]))
            self.assertFalse(tracker.observe([5, 5, 5]))
            self.assertFalse(tracker.observe(None))
            self.assertFalse(tracker.observe([7, 8, 9]))
            self.assertFalse(tracker.observe([7, 8, 9]))
            self.assertTrue(tracker.observe([7, 8, 9]))
            self.assertFalse(tracker.observe([9, 8, 7]))
            self.assertFalse(tracker.observe([9, 8, 7]))
            self.assertTrue(tracker.observe([9, 8, 7]))
        self.assertEqual(self.reopen().profile.read(11).system("world"),
                         {"space": 333, "positions": {"333": [9, 8, 7]}})
        self.assertEqual(self.db.profile.revision, 2)


if __name__ == "__main__":
    unittest.main()
