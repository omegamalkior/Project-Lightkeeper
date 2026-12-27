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
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _session_fixture import make_session, use_server
from progress import Conflict, InvalidSave, store
from progress.game import CharacterStore, GameProfile


FIRST, SECOND = "1234567890", "1234567891"


class GateStorageTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.path = self.root / "characters.json"
        # No game data: every table is empty unless a test puts rows in self.tables
        self.tables = {}
        self.gate = gate = use_server(self, db_path=self.path, tables=self.tables)
        os.environ["DRGATE_TEAM_XP_PER_LEVEL"] = "100"
        self.assertEqual(Path(gate.DB.path), self.path)
        self.enterContext(patch.object(gate, "new_roleid", return_value=int(FIRST)))

    def reopen(self):
        self.gate.DB = self.gate.GateDb(str(self.path))
        return self.gate.DB

    def session(self, avatar):
        """The real session of this saved character, with nothing to send to."""
        return make_session(self.gate, avatar)

    def team_levels(self, rows):
        """The team level table is these rows from now on (the server reads it once)."""
        self.tables["RoleTeamLevelData"] = {str(level): row for level, row in rows.items()}
        self.gate.rewards.team_levels.cache_clear()

    def complete(self, receiver, **details):
        self.gate.GateSession.cs_ReqCreateAvatar(
            receiver, None, 101, "new", dict(details, uid=FIRST, voice=3))

    def test_offer_and_completion_keep_current_steps_and_the_existing_character(self):
        gate = self.gate
        for prologue, expected in ((True, 10), (False, 29)):
            # The first mission is offered when its tables are there (gate.PROLOGUE_TABLES)
            self.tables.clear()
            if prologue:
                self.tables.update(dict.fromkeys(gate.PROLOGUE_TABLES, {"1": {}}))
            with self.subTest(prologue=prologue):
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
        receiver = self.session(held)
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

    def test_attribute_keys_round_trip_as_text_and_ambiguous_keys_fail_closed(self):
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
        for invalid in ({"mods": {"b": {"attr": {18: 3, "18": 2}}}}, {"mods": {"b": {"attr": {True: 3}}}},
                        {"unrelated": {7: 8, "7": 9}}, {"unrelated": {True: 8}}, {"unrelated": {(7, 8): 9}}):
            with self.subTest(invalid=invalid):
                role.update(invalid)
                with self.assertRaises(InvalidSave):
                    db.save()
                self.assertEqual(self.path.read_bytes(), before)
                self.assertEqual(role["mods"]["b"]["attr"], {"18": 5})
                self.assertNotIn("unrelated", role)
        # A number as a key in any other map is saved as text, as json.dump wrote it for the handlers
        # (gate._plain). The character in memory has the same key at once, so that a restart changes nothing.
        role["unrelated"] = {7: 8}
        self.assertTrue(db.save())
        self.assertEqual(role["unrelated"], {"7": 8})
        self.assertEqual(self.reopen().avatars()[FIRST]["unrelated"], {"7": 8})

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
        receiver = self.session(db.avatars()[FIRST])
        self.assertTrue(db.award_team_xp(FIRST, "first", 90))
        self.assertEqual((receiver.avatar["teamLevel"], receiver.avatar["teamExp"]), (3, 3))
        self.team_levels({i: {"exp": 100} for i in range(1, 6)})
        receiver.rewards.team_xp(105)
        db.save()
        db = self.reopen()
        self.assertFalse(db.award_team_xp(FIRST, "first", 999))
        saved = db.avatars()[FIRST]
        self.assertEqual((saved["teamLevel"], saved["teamExp"], saved["pub_info"]["teamLevel"]), (4, 8, 4))
        team = db.data["team_progress"][FIRST]
        self.assertEqual((team["xp"], team["receipts"]), (8, {"first": 90}))

    def test_quest_completion_keeps_the_last_active_step_and_undoes_a_failed_write(self):
        gate = self.gate
        self.tables["taskData_42"] = {"TaskData": {}, "StartNodeID": "sample", "NodeData": {
            "sample": {"Type": "TaskClientNode", "Param": {"idx": 2}, "Output": {}}}}
        gate.DB.add_avatar(dict(roleid=FIRST, login_step=30,
                                quests={"42": {"node": "sample", "count": 2, "done": [1]}}))
        receiver = self.session(gate.DB.avatars()[FIRST])
        quests = receiver.quests
        gate.GateSession.cs_Task__SetTopTask(receiver, None, 42)
        saved = self.path.read_bytes()
        self.assertEqual(json.loads(saved)["avatars"][FIRST]["topTask"], 42)
        told = list(receiver.sent)
        with patch.object(os, "replace", side_effect=OSError("interrupted")), self.assertRaises(OSError):
            quests.complete(42)
        self.assertEqual(receiver.sent, told)  # the client hears nothing of a completion that is not saved
        self.assertEqual(self.path.read_bytes(), saved)
        self.assertEqual(quests.active()["42"], {"node": "sample", "count": 2, "done": [1]})
        self.assertEqual(receiver.avatar["topTask"], 42)
        self.assertNotIn("questsDone", receiver.avatar)

        # Every state that reaches the file has the quest either at its step or done, never neither
        states, replace = [], os.replace

        def watched(source, target):
            replace(source, target)
            if Path(target) == self.path:
                states.append(self.path.read_bytes())

        with patch.object(os, "replace", side_effect=watched):
            quests.complete(42)
        self.assertEqual(receiver.calls("Task.TaskSuccess"), [(42,)])
        first = json.loads(states[0])["avatars"][FIRST]
        self.assertEqual((first["questsDone"], first["quests"]), ({"42": 1}, {}))
        self.assertNotIn("topTask", first)
        # then the player follows no quest (Quests.track(0)), which is a save of its own
        self.assertEqual([json.loads(state)["avatars"][FIRST] for state in states[1:]], [dict(first, topTask=0)])
        self.assertEqual(Path(str(self.path) + ".previous").read_bytes(), states[0])
        db = self.reopen()
        self.assertEqual(db.avatars()[FIRST]["questsDone"], {"42": 1})
        self.assertFalse(db.avatars()[FIRST]["quests"])
        self.assertFalse(db.avatars()[FIRST].get("topTask"))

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
        for key, levels in (("priced", {1: {"exp": 200}, 2: {}}), ("last", {1: {}}), ("unknown", {})):
            with self.subTest(key=key):
                self.path = self.root / f"{key}.json"
                self.team_levels({})
                db = self.reopen()
                db.add_avatar(dict(roleid=FIRST))
                self.assertTrue(db.award_team_xp(FIRST, "earlier", 90))
                old = self.path.read_bytes()
                receiver = self.session(db.avatars()[FIRST])
                self.team_levels(levels)
                receiver.rewards.team_xp(20)
                db.save()
                self.assertEqual(Path(str(self.path) + ".previous").read_bytes(), old)
                db = self.reopen()
                self.assertFalse(db.award_team_xp(FIRST, "earlier", 90))
                team = db.data["team_progress"][FIRST]
                self.assertEqual(team["receipts"], {"earlier": 90})
                saved = db.avatars()[FIRST]
                # Where there is no next level the XP is the season's (rewards.team_xp): all of it
                # is somewhere, and the save and its journal agree
                kept = (110, 0) if key == "priced" else (0, 110)
                self.assertEqual((saved["teamLevel"], saved["teamExp"], team["xp"], saved["season"]["exp"]),
                                 (1, kept[0], kept[0], kept[1]))
                self.assertEqual(team["xp_per_level"], 200 if key == "priced" else None)
                self.assertTrue(db.award_team_xp(FIRST, "next", 90))
                restored = self.reopen().avatars()[FIRST]
                expected = (2, 0) if key == "priced" else (1, 90)
                self.assertEqual((restored["teamLevel"], restored["teamExp"]), expected)
                self.assertEqual(restored["season"]["exp"], kept[1])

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

    def season_pair(self):
        db = self.gate.DB
        for role in (FIRST, SECOND):
            db.add_avatar(dict(roleid=role, showedSeasonID=0, extra=[False, 1]))
        # Establish the normal roster defaults before either writer opens.
        held = db.avatars()[FIRST]
        db.save()
        receiver = SimpleNamespace(avatar=held, set_props=Mock())
        return db, receiver, CharacterStore(self.path)

    def test_stale_season_keeps_new_xp_other_role_equipment_and_exact_previous(self):
        db, receiver, peer = self.season_pair()
        self.assertTrue(peer.award_team_xp(FIRST, "advance", 17))
        self.assertTrue(peer.grant_and_equip_primary(SECOND, 1, "item", 430))
        before = self.path.read_bytes()
        self.gate.GateSession.cs_Season__SetShowedSeason(receiver, None)
        receiver.set_props.assert_called_once_with(None, {"Season_showedSeasonID": self.gate.SEASON})
        self.assertIs(db.avatars()[FIRST], receiver.avatar)
        self.assertEqual(receiver.avatar["teamExp"], 17)
        self.assertEqual(store.sidecar(self.path, ".previous").read_bytes(), before)
        other = self.reopen()
        self.assertEqual(other.avatars()[FIRST]["showedSeasonID"], self.gate.SEASON)
        self.assertEqual(other.primary_weapon(SECOND, 1), ("item", 430))
        self.assertFalse(other.award_team_xp(FIRST, "advance", 999))
        self.assertEqual(other.avatars()[FIRST]["teamExp"], 17)

    def test_higher_season_on_disk_wins_without_replacing_or_announcing_a_lower_value(self):
        db, receiver, peer = self.season_pair()
        higher = self.gate.SEASON + 2
        peer.avatars()[FIRST]["showedSeasonID"] = higher
        peer.save()
        before = self.path.read_bytes()
        with patch.object(os, "replace", side_effect=AssertionError("unexpected replacement")):
            self.gate.GateSession.cs_Season__SetShowedSeason(receiver, None)
            self.gate.GateSession.cs_Season__SetShowedSeason(receiver, None)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(receiver.avatar["showedSeasonID"], higher)
        self.assertIs(receiver.avatar, db.avatars()[FIRST])
        self.assertEqual(receiver.set_props.call_count, 2)
        for call in receiver.set_props.call_args_list:
            self.assertEqual(call.args, (None, {"Season_showedSeasonID": higher}))

    def test_mixed_stale_season_or_invalid_marker_cannot_overwrite_a_newer_save(self):
        db, receiver, peer = self.season_pair()
        peer.award_team_xp(FIRST, "advance", 17)
        before = self.path.read_bytes()
        for case in ("unrelated", "boolean", "another role", "settings", True, -1, "6", None):
            with self.subTest(case=case), self.assertRaises(Conflict):
                receiver.avatar["showedSeasonID"] = 6
                if case == "unrelated":
                    receiver.avatar["guides"] = [2]
                elif case == "boolean":
                    receiver.avatar["extra"][0] = 0
                elif case == "another role":
                    db.avatars()[SECOND]["showedSeasonID"] = 7
                elif case == "settings":
                    db.data["lightkeeper_progress"]["settings"]["new"] = 1
                else:
                    receiver.avatar["showedSeasonID"] = case
                db.save()
            self.assertEqual(self.path.read_bytes(), before)
            self.assertEqual(receiver.avatar["showedSeasonID"], 0)
        self.assertTrue(db.profile.refresh())
        self.assertIs(receiver.avatar["extra"][0], False)
        self.assertEqual(receiver.avatar["teamExp"], 17)

    def test_lost_role_torn_file_or_newer_invalid_marker_cannot_be_replayed(self):
        original = {"avatars": {FIRST: {"roleid": FIRST, "showedSeasonID": 3}}}
        for latest in ({"avatars": {}}, {"avatars": {FIRST: {"roleid": SECOND}}},
                       {"avatars": {FIRST: {"roleid": FIRST, "showedSeasonID": True}}},
                       {"avatars": {FIRST: {"roleid": FIRST, "showedSeasonID": -1}}}, None):
            with self.subTest(latest=latest):
                self.path.write_text(json.dumps(original), encoding="utf8")
                stale = CharacterStore(self.path)
                stale.avatars()[FIRST]["showedSeasonID"] = 6
                raw = json.dumps(latest).encode() if latest is not None else b'{"avatars":'
                self.path.write_bytes(raw)
                with self.assertRaises((Conflict, InvalidSave)):
                    stale.save()
                self.assertEqual(self.path.read_bytes(), raw)

    def test_preexisting_temporary_save_blocks_changes_without_rotating_history(self):
        db, receiver, peer = self.season_pair()
        previous = store.sidecar(self.path, ".previous")
        pending = Path(str(self.path) + ".tmp")
        pending.write_bytes(b"unresolved")
        before = self.path.read_bytes(), previous.read_bytes()
        self.assertFalse(db.save())
        with self.assertRaises(FileExistsError):
            self.gate.GateSession.cs_Season__SetShowedSeason(receiver, None)
        with self.assertRaises(FileExistsError):
            peer.award_team_xp(FIRST, "credit", 17)
        receiver.set_props.assert_not_called()
        self.assertEqual(receiver.avatar["showedSeasonID"], 0)
        self.assertEqual(pending.read_bytes(), b"unresolved")
        self.assertEqual((self.path.read_bytes(), previous.read_bytes()), before)
        pending.rename(self.root / "held-by-test")
        self.gate.GateSession.cs_Season__SetShowedSeason(receiver, None)
        self.assertEqual(self.reopen().avatars()[FIRST]["showedSeasonID"], self.gate.SEASON)

    def test_second_race_stops_season_retry_and_never_loses_the_new_writer(self):
        db, receiver, peer = self.season_pair()
        peer.award_team_xp(FIRST, "advance", 17)
        commit = store.commit
        attempts = []

        def race(path, snapshot, draft, *args):
            if draft["_game"]["avatars"][FIRST]["showedSeasonID"] == self.gate.SEASON:
                attempts.append(snapshot)
                if len(attempts) == 2:
                    peer.grant_and_equip_primary(SECOND, 1, "item", 430)
            return commit(path, snapshot, draft, *args)

        with patch.object(store, "commit", side_effect=race), self.assertRaises(Conflict):
            self.gate.GateSession.cs_Season__SetShowedSeason(receiver, None)
        self.assertEqual(len(attempts), 2)
        receiver.set_props.assert_not_called()
        self.assertEqual(receiver.avatar["showedSeasonID"], 0)
        self.assertTrue(db.profile.refresh())
        self.assertEqual(db.primary_weapon(SECOND, 1), ("item", 430))
        self.assertEqual(receiver.avatar["teamExp"], 17)
        self.assertEqual(receiver.avatar["showedSeasonID"], 0)

    def test_failed_season_retry_restores_newer_state_until_explicit_resubmission(self):
        db, receiver, peer = self.season_pair()
        peer.award_team_xp(FIRST, "credit", 17)
        before = self.path.read_bytes()
        replace = os.replace

        def stop_primary(source, target):
            if Path(target) == self.path:
                raise OSError("simulated interruption")
            replace(source, target)

        with patch.object(os, "replace", side_effect=stop_primary), self.assertRaises(OSError):
            self.gate.GateSession.cs_Season__SetShowedSeason(receiver, None)
        receiver.set_props.assert_not_called()
        self.assertEqual(receiver.avatar["teamExp"], 17)
        self.assertEqual(receiver.avatar["showedSeasonID"], 0)
        self.assertFalse(db.save())
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(store.sidecar(self.path, ".previous").read_bytes(), before)
        self.gate.GateSession.cs_Season__SetShowedSeason(receiver, None)
        self.assertEqual(self.reopen().avatars()[FIRST]["showedSeasonID"], self.gate.SEASON)

    def test_busy_writer_does_not_retry_or_report_an_unsaved_season(self):
        db, receiver, peer = self.season_pair()
        peer.award_team_xp(FIRST, "credit", 17)
        before = self.path.read_bytes()
        with store.exclusive(self.path), patch.object(store, "exclusive", wraps=store.exclusive) as lock:
            with self.assertRaises(Conflict):
                self.gate.GateSession.cs_Season__SetShowedSeason(receiver, None)
            self.assertEqual(lock.call_count, 1)
        receiver.set_props.assert_not_called()
        self.assertEqual(receiver.avatar["showedSeasonID"], 0)
        self.assertEqual(self.path.read_bytes(), before)
        self.gate.GateSession.cs_Season__SetShowedSeason(receiver, None)
        self.assertEqual(receiver.avatar["teamExp"], 17)
        self.assertEqual(receiver.avatar["showedSeasonID"], self.gate.SEASON)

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
