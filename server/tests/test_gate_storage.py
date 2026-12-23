"""The current gate's storage boundary, with disposable files and no transport."""
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))

from progress import Conflict, InvalidSave, store
from progress.game import CharacterStore, GameProfile


FIRST, SECOND = "1234567890", "1234567891"


class GateStorageTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.path = self.root / "characters.json"
        self.enterContext(patch.dict(os.environ))
        for key in list(os.environ):
            if key.startswith(("DRGATE_", "LIGHTKEEPER_")):
                del os.environ[key]
        os.environ.update(DRGATE_DB=str(self.path), DRGATE_TEAM_XP_PER_LEVEL="100")
        self.enterContext(patch.dict(sys.modules))
        for name in ("gate", "abilities", "characters", "combat", "enemies", "prologue", "quests", "rewards"):
            sys.modules.pop(name, None)
        import gate
        self.gate = gate
        self.enterContext(patch.object(gate, "game_table", side_effect=AssertionError("unexpected table read")))
        self.assertEqual(Path(gate.DB.path), self.path)
        self.enterContext(patch.object(gate, "new_roleid", return_value=int(FIRST)))

    def reopen(self):
        self.gate.DB = self.gate.GateDb(str(self.path))
        return self.gate.DB

    def complete(self, receiver, **details):
        self.gate.GateSession.cs_ReqCreateAvatar(
            receiver, None, 101, "new", dict(details, uid=FIRST, voice=3))

    def test_offer_and_completion_keep_current_steps_and_the_existing_character(self):
        gate = self.gate
        for prologue, expected in ((True, 10), (False, 29)):
            with self.subTest(prologue=prologue), patch.object(gate, "PROLOGUE", prologue):
                self.path = self.root / f"slot-{prologue}.json"
                db = self.reopen()
                db.offer_character()
                first = self.path.read_bytes()
                db = self.reopen()
                db.offer_character()
                self.assertEqual(self.path.read_bytes(), first)
                old = db.avatars()[FIRST]
                self.assertEqual(old["login_step"], expected)
                # The prologue advances this slot before the creation screen.
                old.update(login_step=29, prologue_step=6, items={"7": 2}, teamLevel=2, teamExp=13)
                old["pub_info"]["teamLevel"] = 2
                db.save()
                db = self.reopen()
                before = self.path.read_bytes()
                receiver = Mock()
                self.complete(receiver, bodyType=1, items={}, prologue_step=0)
                receiver.avatar_login.assert_called_once_with(int(FIRST))
                revision = db.profile.revision
                db = self.reopen()
                self.assertEqual(tuple(db.avatars()), (FIRST,))
                saved = db.avatars()[FIRST]
                self.assertEqual((saved["login_step"], saved["name"], saved["prologue_step"]), (30, "new", 6))
                self.assertEqual((saved["items"], saved["teamExp"]), ({"7": 2}, 13))
                info = saved["pub_info"]
                self.assertEqual((info["name"], info["voice"], info["bodyType"], info["teamLevel"]),
                                 ("new", 3, 1, 2))
                self.assertEqual(Path(str(self.path) + ".previous").read_bytes(), before)
                with self.assertRaises(ValueError):
                    db.add_avatar(dict(saved, name="replacement"))
                self.assertEqual(self.reopen().profile.revision, revision)

    def test_finished_or_invalid_slot_never_allocates_a_second_character(self):
        self.gate.DB.offer_character()
        receiver = Mock()
        self.complete(receiver)
        before = self.path.read_bytes()
        self.reopen()
        self.gate.new_roleid.return_value = int(SECOND)
        for uid in (FIRST, int(FIRST), "0" + FIRST, "missing", int(SECOND), True, False, 1.5):
            with self.subTest(uid=uid):
                receiver.reset_mock()
                self.gate.GateSession.cs_ReqCreateAvatar(receiver, None, 101, "new", dict(uid=uid))
                receiver.entity_call.assert_called_once_with("OnCreateAvatarResult", 1, 0)
                receiver.avatar_login.assert_not_called()
                self.assertEqual(self.path.read_bytes(), before)
        self.gate.GateSession.cs_ReqCreateAvatar(receiver, None, 101, "another", {})
        self.assertEqual(self.reopen().profile.roles(), (FIRST, SECOND))

    def test_older_prologue_step_uses_current_checkpoint_without_rewriting_history(self):
        db = self.gate.DB
        db.add_avatar(dict(roleid=FIRST, login_step=self.gate.LOGIN_STEP_M1, prologue_step=8))
        db.avatars()[FIRST]["guides"] = [4]
        db.save()
        before = self.path.read_bytes()
        role = self.reopen().avatars()[FIRST]
        receiver = SimpleNamespace(avatar=role, step=-1, resume=Mock())
        with patch.object(self.gate.prologue, "STORY", [{"back": 1}, {}, {"back": 2}, {}]):
            self.gate.GateSession.cs_Space__OnTeleportDoneSec(receiver, None)
        receiver.resume.assert_called_once_with(2)
        self.assertEqual((role["prologue_step"], role["guides"]), (8, [4]))
        self.assertEqual(self.path.read_bytes(), before)

    def test_failed_completion_never_reports_success_and_retries_in_place(self):
        self.gate.DB.offer_character()
        before = self.path.read_bytes()
        receiver = Mock()
        with patch.object(os, "replace", side_effect=OSError("write failed")):
            self.complete(receiver)
        receiver.entity_call.assert_called_once_with("OnCreateAvatarResult", 1, 0)
        receiver.avatar_login.assert_not_called()
        self.assertEqual(self.path.read_bytes(), before)
        self.complete(receiver)
        self.assertEqual(self.reopen().avatars()[FIRST]["login_step"], 30)

    def test_two_characters_preserve_legacy_fields_and_keep_current_avatar_live(self):
        data = {"avatars": {FIRST: dict(roleid=FIRST, name="old", login_step=30)}, "extra": [7, False]}
        self.path.write_text(json.dumps(data), encoding="utf8")
        original = self.path.read_bytes()
        db = self.reopen()
        held = db.avatars()[FIRST]
        self.assertEqual(self.path.read_bytes(), original)
        db.add_avatar(dict(roleid=SECOND, name="other", login_step=30))
        prior = self.root / "prior.json"
        GameProfile.recover_to(self.path, prior)
        self.assertEqual(prior.read_bytes(), original)
        receiver = SimpleNamespace(avatar=held, avatar_id=1, set_props=Mock())
        for number in (8, 2, 8):
            self.gate.GateSession.cs_Guide__RecordGuidanceProgress(receiver, None, number)
        self.gate.GateSession.cs_Season__SetShowedSeason(receiver, None)
        self.assertIs(db.avatars()[FIRST], held)
        db = self.reopen()
        self.assertEqual(db.avatars()[FIRST]["guides"], [2, 8])
        self.assertEqual(db.avatars()[FIRST]["showedSeasonID"], self.gate.SEASON)
        self.assertEqual(db.avatars()[SECOND]["pub_info"]["name"], "other")
        self.assertNotIn("guides", db.avatars()[SECOND])
        self.assertEqual(db.data["extra"], [7, False])
        self.assertEqual(db.profile.roles(), (FIRST, SECOND))

    def test_attribute_keys_round_trip_but_ambiguous_or_unrelated_maps_fail_closed(self):
        db = self.gate.DB
        db.add_avatar(dict(roleid=FIRST, name="old"))
        role = db.avatars()[FIRST]
        role.update(artifacts={"a": {"randAttr": {17: 4}}}, mods={"b": {"attr": {18: 5}}})
        db.save()
        db = self.reopen()
        role = db.avatars()[FIRST]
        self.assertEqual(role["artifacts"]["a"]["randAttr"], {"17": 4})
        self.assertEqual(role["mods"]["b"]["attr"], {"18": 5})
        before = self.path.read_bytes()
        for invalid in ({"mods": {"b": {"attr": {18: 3, "18": 2}}}},
                        {"mods": {"b": {"attr": {True: 3}}}}, {"unrelated": {7: 8}}):
            role.update(invalid)
            with self.assertRaises(InvalidSave):
                db.save()
            self.assertEqual(self.path.read_bytes(), before)
            self.assertEqual(role["mods"]["b"]["attr"], {"18": 5})

    def test_equivalent_integer_attributes_cannot_poison_the_next_transaction(self):
        db = self.gate.DB
        db.add_avatar(dict(roleid=FIRST, mods={"m": {"attr": {"1": 2}}}))
        role = db.avatars()[FIRST]
        db.save()
        before = self.path.read_bytes()
        role["mods"]["m"]["attr"] = {1: 2}
        with patch.object(os, "replace", side_effect=AssertionError("unexpected replacement")):
            self.assertFalse(db.save())
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(role["mods"]["m"]["attr"], {"1": 2})
        self.assertTrue(db.award_team_xp(FIRST, "new", 1))
        self.assertEqual(self.reopen().avatars()[FIRST]["mods"]["m"]["attr"], {"1": 2})

    def test_gate_and_shared_credits_keep_one_total_in_both_directions(self):
        db = self.gate.DB
        db.add_avatar(dict(roleid=FIRST, name="one", teamLevel=2, teamExp=13,
                           pub_info={"teamLevel": 2}))
        receiver = SimpleNamespace(avatar=db.avatars()[FIRST], avatar_id=1,
                                   set_props=Mock(), combat=Mock())
        self.assertTrue(db.award_team_xp(FIRST, "first", 90))
        self.assertEqual((receiver.avatar["teamLevel"], receiver.avatar["teamExp"]), (3, 3))
        rewards = self.gate.rewards
        levels = {i: {"exp": 100} for i in range(1, 6)}
        with patch.object(rewards, "team_levels", return_value=levels), \
                patch.object(rewards, "reward_level", return_value=1):
            rewards.Rewards(receiver).team_xp(105)
            db.save()
        db = self.reopen()
        self.assertFalse(db.award_team_xp(FIRST, "first", 999))
        saved = db.avatars()[FIRST]
        self.assertEqual((saved["teamLevel"], saved["teamExp"], saved["pub_info"]["teamLevel"]), (4, 8, 4))
        team = db.data["team_progress"][FIRST]
        self.assertEqual((team["xp"], team["receipts"]), (8, {"first": 90}))

    def test_quest_completion_keeps_the_last_active_step_and_undoes_a_failed_write(self):
        gate = self.gate
        gate.DB.add_avatar(dict(roleid=FIRST, login_step=30,
                                quests={"42": {"node": "sample", "count": 2, "done": [1]}}))
        receiver = SimpleNamespace(avatar=gate.DB.avatars()[FIRST], avatar_id=1, set_attr=Mock(),
                                   set_props=Mock(), log=Mock())
        gate.GateSession.cs_Task__SetTopTask(receiver, None, 42)
        saved = self.path.read_bytes()
        quests = gate.quests.Quests(receiver)
        with patch.object(os, "replace", side_effect=OSError("interrupted")), self.assertRaises(OSError):
            quests.complete(42)
        receiver.set_attr.assert_not_called()
        self.assertEqual(self.path.read_bytes(), saved)
        self.assertEqual(quests.active()["42"]["count"], 2)
        self.assertEqual(receiver.avatar["topTask"], 42)
        with patch.object(gate.quests, "script", return_value={"TaskData": {}}):
            quests.complete(42)
        db = self.reopen()
        self.assertEqual(db.avatars()[FIRST]["questsDone"], {"42": 1})
        self.assertFalse(db.avatars()[FIRST]["quests"])
        self.assertNotIn("topTask", db.avatars()[FIRST])
        self.assertEqual(Path(str(self.path) + ".previous").read_bytes(), saved)

    def test_invalid_existing_totals_are_never_repriced_on_first_shared_credit(self):
        for value in (True, -1, 105):
            with self.subTest(value=value):
                self.path = self.root / f"xp-{value}.json"
                db = self.reopen()
                db.add_avatar(dict(roleid=FIRST, teamLevel=2, teamExp=value))
                before = self.path.read_bytes()
                with self.assertRaises(InvalidSave):
                    db.award_team_xp(FIRST, "first", 12)
                self.assertEqual(self.path.read_bytes(), before)

    def test_conflicting_live_and_journal_totals_cannot_discard_an_award(self):
        db = self.gate.DB
        db.add_avatar(dict(roleid=FIRST))
        db.award_team_xp(FIRST, "first", 5)
        before = self.path.read_bytes()
        db.avatars()[FIRST]["teamExp"] = 8
        db.data["team_progress"][FIRST]["xp"] = 14
        with self.assertRaises(InvalidSave):
            db.save()
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(db.avatars()[FIRST]["teamExp"], 5)

    def test_first_journal_cannot_silently_overwrite_a_second_live_edit(self):
        db = self.gate.DB
        db.add_avatar(dict(roleid=FIRST, teamLevel=1, teamExp=5))
        before = self.path.read_bytes()

        def conflicting(draft):
            draft.system("team").update(xp=8, xp_per_level=100, receipts={"a": 3})
            draft.system("avatar")["teamExp"] = 12
            return True

        with self.assertRaises(InvalidSave):
            db.profile.transact(FIRST, conflicting)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.reopen().avatars()[FIRST]["teamExp"], 5)

    def test_native_reward_survives_a_different_level_cost_or_missing_next_row(self):
        rewards = self.gate.rewards
        for key, levels in (("priced", {1: {"exp": 200}, 2: {}}), ("last", {1: {}}), ("unknown", {})):
            with self.subTest(key=key):
                self.path = self.root / f"{key}.json"
                db = self.reopen()
                db.add_avatar(dict(roleid=FIRST))
                self.assertTrue(db.award_team_xp(FIRST, "earlier", 90))
                old = self.path.read_bytes()
                receiver = SimpleNamespace(avatar=db.avatars()[FIRST], avatar_id=1,
                                           set_props=Mock(), combat=Mock())
                with patch.object(rewards, "team_levels", return_value=levels):
                    rewards.Rewards(receiver).team_xp(20)
                    db.save()
                self.assertEqual(Path(str(self.path) + ".previous").read_bytes(), old)
                db = self.reopen()
                self.assertFalse(db.award_team_xp(FIRST, "earlier", 90))
                team = db.data["team_progress"][FIRST]
                self.assertEqual(team["receipts"], {"earlier": 90})
                self.assertEqual((db.avatars()[FIRST]["teamLevel"], db.avatars()[FIRST]["teamExp"], team["xp"]),
                                 (1, 110, 110))
                self.assertEqual(team["xp_per_level"], 200 if key == "priced" else None)
                self.assertTrue(db.award_team_xp(FIRST, "next", 90))
                restored = self.reopen().avatars()[FIRST]
                expected = (2, 0) if key == "priced" else (1, 200)
                self.assertEqual((restored["teamLevel"], restored["teamExp"]), expected)

    def test_older_writer_cannot_silently_attach_an_untracked_character(self):
        db = self.gate.DB
        db.add_avatar(dict(roleid=FIRST, name="one"))
        db.award_team_xp(FIRST, "first", 9)
        # Simulate a writer that adds to avatars without the ownership journal.
        raw = json.loads(self.path.read_bytes())
        raw["avatars"][SECOND] = dict(roleid=SECOND, name="other")
        self.path.write_text(json.dumps(raw), encoding="utf8")
        before = self.path.read_bytes()
        with self.assertRaisesRegex(InvalidSave, "roster disagree"):
            self.reopen()
        with self.assertRaises(Conflict):
            db.save()
        self.assertEqual(self.path.read_bytes(), before)

    def test_interrupted_rotation_is_not_an_empty_character_file(self):
        orphan = Path(str(self.path) + ".previous.pending-test")
        orphan.write_bytes(b'{"avatars": {}}')
        with self.assertRaises(InvalidSave):
            self.reopen()
        self.assertFalse(self.path.exists())
        self.assertEqual(orphan.read_bytes(), b'{"avatars": {}}')

    def test_direct_save_reads_once_and_stale_callbacks_never_run(self):
        db = self.gate.DB
        db.add_avatar(dict(roleid=FIRST, name="one"))
        stale = CharacterStore(self.path)
        db.avatars()[FIRST]["guides"] = [1]
        for changed in (True, False):
            with patch.object(store, "read", wraps=store.read) as read:
                self.assertIs(db.save(), changed)
                read.assert_called_once_with(db.profile.path)
        change = Mock(return_value=True)
        with self.assertRaises(Conflict):
            stale.transact(change)
        change.assert_not_called()
        with self.assertRaises(Conflict):
            stale.save()

    def test_legacy_team_fields_are_projected_only_for_the_edited_role(self):
        untouched = dict(roleid=SECOND, pub_info={"teamLevel": 2}, extra="retained")
        game = {"avatars": {FIRST: dict(roleid=FIRST), SECOND: untouched},
                "team_progress": {SECOND: {"xp": 8, "xp_per_level": 50, "receipts": {}}}}
        self.path.write_text(json.dumps(game), encoding="utf8")
        db = CharacterStore(self.path)
        db.award_team_xp(FIRST, "first", 50)
        self.assertEqual(json.loads(self.path.read_bytes())["avatars"][SECOND], untouched)
        before = self.path.read_bytes()
        role = self.reopen().avatars()[SECOND]
        self.assertEqual((role["teamLevel"], role["teamExp"]), (2, 8))
        self.assertEqual(self.path.read_bytes(), before)

    def test_first_credit_uses_the_active_level_over_an_uninitialized_roster(self):
        db = self.gate.DB
        db.add_avatar(dict(roleid=FIRST, pub_info={"teamLevel": 1}, teamLevel=3, teamExp=88))
        self.assertTrue(db.award_team_xp(FIRST, "first", 27))
        db = self.reopen()
        avatar = db.avatars()[FIRST]
        self.assertEqual((avatar["teamLevel"], avatar["teamExp"], avatar["pub_info"]["teamLevel"]), (4, 15, 4))
        self.assertFalse(db.award_team_xp(FIRST, "first", 99))

    def test_first_shared_credit_cannot_choose_between_disagreeing_saved_levels(self):
        db = self.gate.DB
        db.add_avatar(dict(roleid=FIRST, pub_info={"teamLevel": 2}, teamLevel=4, teamExp=13))
        before = self.path.read_bytes()
        with self.assertRaises(InvalidSave):
            db.award_team_xp(FIRST, "first", 5)
        self.assertEqual(self.path.read_bytes(), before)

    def test_repeat_and_stale_saves_preserve_primary_and_recovery(self):
        db = self.gate.DB
        db.add_avatar(dict(roleid=FIRST, name="one"))
        stale = CharacterStore(self.path)
        role = db.avatars()[FIRST]
        role["guides"] = [1]
        db.save()
        path = Path(str(self.path) + ".previous")
        data, prior = self.path.read_bytes(), path.read_bytes()
        with patch.object(os, "replace", side_effect=AssertionError("unexpected replacement")):
            self.assertFalse(db.save())
            stale.avatars()[FIRST]["guides"] = [2]
            with self.assertRaises(Conflict):
                stale.save()
        self.assertEqual((self.path.read_bytes(), path.read_bytes()), (data, prior))
        with patch.object(os, "replace", side_effect=OSError("interrupted")), self.assertRaises(OSError):
            role["guides"] = [2]
            db.save()
        self.assertEqual(role["guides"], [1])
        self.assertEqual(self.reopen().avatars()[FIRST]["guides"], [1])


if __name__ == "__main__":
    unittest.main()
