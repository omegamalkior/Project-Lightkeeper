"""Fresh-profile gate_db initialization and first-login invariant tests. -G"""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _session_fixture import use_server


class FreshProfileInvariantTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.path = self.root / "gate_db.json"
        # No game data: every table is empty unless a test puts rows in self.tables
        self.tables = {}
        self.gate = use_server(self, db_path=self.path, tables=self.tables)
        os.environ["DRGATE_TEAM_XP_PER_LEVEL"] = "100"
        from progress.game import CharacterStore

        self.CharacterStore = CharacterStore

    def make_session(self, eid=b"acct000000000001"):
        session = self.gate.GateSession(Mock(sessions={}), ("127.0.0.1", 1), b"\x7f\x00\x00\x01\x11\x96")
        session.entity_id = eid
        session.guids[eid] = 1
        session.call = Mock()
        return session

    def test_offer_character_is_clean_across_avatars_save_and_refresh(self):
        for prologue in (False, True):
            # The first mission is offered when its tables are there (gate.PROLOGUE_TABLES)
            self.tables.clear()
            if prologue:
                self.tables.update(dict.fromkeys(self.gate.PROLOGUE_TABLES, {"1": {}}))
            with self.subTest(prologue=prologue):
                path = self.root / f"offer-{prologue}.json"
                db = self.gate.DB = self.gate.GateDb(str(path))
                db.offer_character()
                raw = path.read_bytes()
                rev = db.profile.revision
                rid = next(iter(db.data["avatars"]))
                self.assertEqual(db.avatars()[rid]["login_step"],
                                 self.gate.LOGIN_STEP_M1 if prologue else self.gate.LOGIN_STEP_M2DONE)
                with patch.object(os, "replace", side_effect=AssertionError("unexpected disk churn")):
                    self.assertFalse(db.save())
                self.assertEqual(db.profile.revision, rev)
                self.assertEqual(path.read_bytes(), raw)
                self.assertFalse(Path(str(path) + ".previous").exists())
                # Peer commit followed by login-boundary refresh succeeds cleanly.
                peer = self.CharacterStore(path)
                peer.add_avatar({"roleid": "9999999999", "name": "peer"})
                self.assertTrue(db.profile.refresh())
                self.assertIn("9999999999", db.data["avatars"])

    def test_first_login_and_arrival_preserve_clean_snapshot_for_season_retry_and_refresh(self):
        db = self.gate.DB = self.gate.GateDb(str(self.path))
        session = self.make_session()
        session.login_reply()
        rid = next(iter(db.data["avatars"]))
        session.cs_ReqCreateAvatar(session.entity_id, "a803", "WolfFresh",
                                   {"uid": rid, "bodyType": 0, "voice": 2, "pronoun": 2})
        session.cs_Space__OnTeleportDone(session.avatar_id)
        # What the login and the arrival have put into the save (the quests, the season, ...) is in the file
        before_save = self.path.read_bytes()
        self.assertEqual(json.loads(before_save)["avatars"][rid], session.avatar)
        with patch.object(os, "replace", side_effect=AssertionError("unexpected no-op write")):
            self.assertFalse(db.save())
        self.assertEqual(self.path.read_bytes(), before_save)

        # Peer commits XP while fresh player dismisses the season banner.
        peer = self.CharacterStore(self.path)
        self.assertTrue(peer.award_team_xp(rid, "peer_credit", 25))
        before_season = self.path.read_bytes()
        session.cs_Season__SetShowedSeason(session.avatar_id)
        self.assertEqual(session.avatar["showedSeasonID"], self.gate.SEASON)
        self.assertEqual(session.avatar["teamExp"], 25)
        self.assertEqual(Path(str(self.path) + ".previous").read_bytes(), before_season)

        reopened = self.gate.GateDb(str(self.path))
        saved = reopened.data["avatars"][rid]
        self.assertEqual((saved["showedSeasonID"], saved["teamExp"]), (self.gate.SEASON, 25))

    def test_direct_create_and_reopened_login_support_season_retry_and_refresh(self):
        db = self.gate.DB = self.gate.GateDb(str(self.path))
        roleid = db.create_avatar("a803", "DirectFresh", {})
        rid = str(roleid)
        # Reopen in a fresh server instance, log in, arrive, then race with a peer.
        db = self.gate.DB = self.gate.GateDb(str(self.path))
        session = self.make_session()
        session.cs_ReqAvatarLogin(session.entity_id, roleid)
        session.cs_Space__OnTeleportDone(session.avatar_id)
        with patch.object(os, "replace", side_effect=AssertionError("unexpected no-op write")):
            self.assertFalse(db.save())
        peer = self.CharacterStore(self.path)
        self.assertTrue(peer.award_team_xp(rid, "peer_credit", 15))
        session.cs_Season__SetShowedSeason(session.avatar_id)
        self.assertEqual((session.avatar["showedSeasonID"], session.avatar["teamExp"]),
                         (self.gate.SEASON, 15))
        # Another peer write can still be picked up via refresh() at a clean boundary.
        peer2 = self.CharacterStore(self.path)
        self.assertTrue(peer2.award_team_xp(rid, "peer_credit_2", 10))
        self.assertTrue(db.profile.refresh())
        self.assertEqual(session.avatar["teamExp"], 25)

    def test_pending_slot_completion_preserves_existing_region_and_seeds_legacy_slot(self):
        db = self.gate.DB = self.gate.GateDb(str(self.path))
        # Simulate a legacy pending slot written without pub_info or rewardCounts.
        db.add_avatar({"roleid": "1234567890", "name": "", "region": 3, "login_step": self.gate.LOGIN_STEP_M2DONE})
        roleid = db.create_avatar("a803", "Named", {"uid": "1234567890", "bodyType": 1, "voice": 3})
        self.assertEqual(roleid, 1234567890)
        saved = json.loads(self.path.read_bytes())["avatars"]["1234567890"]
        self.assertEqual(saved["region"], 3)
        self.assertEqual(saved["pub_info"]["region"], 3)
        self.assertEqual(saved["pub_info"]["name"], "Named")
        self.assertEqual(saved["pub_info"]["teamLevel"], 1)
        self.assertIn("lastOnline", saved["pub_info"])
        self.assertEqual(saved["rewardCounts"], {"dailyCounts": {}, "lifeCounts": {}})

    def test_req_avatar_login_rejects_unknown_or_malformed_uid(self):
        db = self.gate.DB = self.gate.GateDb(str(self.path))
        db.offer_character()
        raw = self.path.read_bytes()
        for bad_uid in (9999999999, "9999999999", "0123456789", "bad", True, False, 0, -5, None, 1 << 63):
            with self.subTest(uid=bad_uid):
                receiver = Mock()
                self.gate.GateSession.cs_ReqAvatarLogin(receiver, None, bad_uid)
                receiver.entity_call.assert_called_once_with("OnLoginAvatarResult", 1, 0, "Unknown character")
                receiver.avatar_login.assert_not_called()
        self.assertEqual(self.path.read_bytes(), raw)

    def test_create_avatar_rejects_invalid_name_and_prefab_types(self):
        db = self.gate.DB = self.gate.GateDb(str(self.path))
        db.offer_character()
        raw = self.path.read_bytes()
        for prefab, name in ((None, "ok"), (True, "ok"), (["bad"], "ok"),
                             ("a803", None), ("a803", 123), ("a803", {"bad": 1})):
            with self.subTest(prefab=prefab, name=name):
                receiver = Mock()
                self.gate.GateSession.cs_ReqCreateAvatar(receiver, None, prefab, name, {})
                receiver.entity_call.assert_called_once_with("OnCreateAvatarResult", 1, 0)
                receiver.avatar_login.assert_not_called()
        self.assertEqual(self.path.read_bytes(), raw)


if __name__ == "__main__":
    unittest.main()
