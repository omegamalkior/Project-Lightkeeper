"""Local synthetic roles only. Each CLI call opens a new process."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))
import social_state as social


class SocialTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "social.sqlite3"

    def do(self, command):
        return social.perform(self.db, *command.split())

    def denied(self, *commands):
        for command in commands:
            with self.subTest(command=command), self.assertRaises(ValueError):
                self.do(command)

    def test_view_is_bound_to_role_even_with_identical_empty_state(self):
        view = ("1", self.do("1 show"))
        self.assertEqual(view[1], self.do("2 show"))
        with self.assertRaisesRegex(ValueError, "Social state changed"):
            social.perform(self.db, "2", "create", "Example", expected_view=view)
        self.assertIsNone(self.do("2 show")["clan"])
        social.perform(self.db, "1", "create", "Example", expected_view=view)
        self.assertEqual(self.do("1 show")["clan"]["rank"], "owner")

    def test_stale_confirmation_is_rejected_before_mutation(self):
        view = ("1", self.do("1 create Example"))
        self.do("1 disband")
        new = self.do("1 create Example")
        self.assertNotEqual(view[1]["clan"]["id"], new["clan"]["id"])
        with self.assertRaisesRegex(ValueError, "Social state changed"):
            social.perform(self.db, "1", "disband", expected_view=view)
        self.assertEqual(self.do("1 show"), new)

    def test_replaced_request_is_a_new_decision(self):
        self.do("1 request 2")
        first = self.do("2 show")
        self.do("1 cancel 2")
        self.do("1 request 2")
        with self.assertRaisesRegex(ValueError, "Social state changed"):
            social.perform(self.db, "2", "accept", "1", expected_view=("2", first))
        self.assertEqual(self.do("2 show")["incoming"], ["1"])

    def test_invite_revision_survives_restart_and_is_scoped(self):
        self.do("1 create Local")
        self.do("1 invite 2")
        old = self.cli("2", "show")
        self.cli("1", "revoke", "2")
        self.cli("1", "invite", "2")
        with self.assertRaisesRegex(ValueError, "Social state changed"):
            social.perform(self.db, "2", "join", "1", expected_view=("2", old))
        fresh = self.cli("2", "show")
        self.do("3 request 4")
        self.do("5 create Other")
        joined = social.perform(self.db, "2", "join", "1", expected_view=("2", fresh))
        self.assertEqual(joined["clan"]["rank"], "member")

    def test_rejoined_member_invalidates_another_officers_confirmation(self):
        for action in ("1 create Local", "1 invite 2", "2 join 1",
                       "1 invite 3", "3 join 1", "1 promote 3"):
            self.do(action)
        old = self.do("3 show")
        self.do("2 leave")
        self.do("1 invite 2")
        self.do("2 join 1")
        with self.assertRaisesRegex(ValueError, "Social state changed"):
            social.perform(self.db, "3", "kick", "2", expected_view=("3", old))
        self.assertIn("2", self.do("3 show")["clan"]["members"])

    def cli(self, *args):
        output = subprocess.check_output(
            [sys.executable, "-I", "-B", str(SERVER / "social_state.py"), "--db", str(self.db), *args],
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return json.loads(output)

    def test_separate_processes(self):
        self.cli("1", "request", "2")
        self.assertEqual(self.cli("2", "show")["incoming"], ["1"])
        self.cli("2", "accept", "1")
        clan = self.cli("1", "create", "Example clan")["clan"]
        self.cli("1", "invite", "2")
        self.assertEqual(self.cli("2", "show")["invitations"][0]["id"], clan["id"])
        self.cli("2", "join", str(clan["id"]))
        self.denied("2 kick 1", "2 promote 1", "2 disband", "2 join 1")
        self.assertEqual(self.cli("1", "show")["friends"], ["2"])
        self.cli("1", "promote", "2")
        self.assertEqual(self.cli("2", "show")["clan"]["rank"], "deputy")
        self.cli("1", "transfer", "2")
        self.assertEqual(self.cli("1", "show")["clan"]["members"],
                         {"1": "member", "2": "owner"})
        self.cli("1", "leave")
        self.assertIsNone(self.cli("1", "show")["clan"])
        self.assertEqual(self.cli("2", "show")["friends"], ["1"])
        self.cli("2", "disband")
        self.assertIsNone(self.cli("2", "show")["clan"])

    def test_friend_lifecycle(self):
        self.denied("1 request 1", "01 request 2", "1 accept 2", "1 remove 2")
        self.do("1 request 2")
        self.denied("1 accept 2", "2 request 1", "1 decline 2", "2 cancel 1")
        self.do("2 decline 1")
        self.do("2 request 1")
        self.do("2 cancel 1")
        self.do("1 request 2")
        self.do("2 accept 1")
        self.denied("2 accept 1", "1 request 2")
        self.do("1 remove 2")
        self.assertEqual(self.do("2 show")["friends"], [])
        self.do("2 request 1")
        self.do("1 accept 2")
        self.do("2 block 1")
        self.denied("1 request 2", "2 request 1")
        self.do("2 unblock 1")
        self.assertEqual(self.do("1 show")["friends"], [])

    def test_clan_scope(self):
        for command in ("1 create alpha", "1 invite 2", "2 join 1", "1 promote 2",
                        "2 invite 3", "3 join 1", "4 create beta"):
            self.do(command)
        self.denied("1 leave", "1 transfer 1", "1 kick 4", "4 demote 2",
                    "2 kick 1", "2 transfer 3", "2 promote 3", "3 invite 5",
                    "1 invite 4", "3 create other", "2 disband")
        self.do("2 kick 3")
        self.do("2 invite 3")
        self.do("1 demote 2")
        self.denied("3 join 1", "2 invite 3")
        self.do("1 invite 3")
        self.do("1 disband")
        self.denied("3 join 1")
        self.assertIsNone(self.do("2 show")["clan"])
        self.assertEqual(self.do("4 show")["clan"]["rank"], "owner")

    def test_stale_invites(self):
        self.do("1 create first")
        self.do("3 create second")
        for action in ("2 reject 1", "1 revoke 2", "2 block 1"):
            self.do("1 invite 2")
            self.do(action)
            self.denied("2 join 1")
        self.denied("1 invite 2")
        self.do("2 unblock 1")
        self.do("1 invite 2")
        self.do("3 invite 2")
        self.do("2 join 2")
        self.do("2 leave")
        self.denied("2 join 1", "2 join 2")

    def test_membership_update_grants_invite_after_restart(self):
        for cmd in ("11 create Sample", "11 invite 22", "22 join 1"):
            self.do(cmd)
        with self.assertRaisesRegex(ValueError, "officer required"):
            self.do("22 invite 33")
        self.do("11 promote 22")
        for actor in ("11", "22"):
            clan = self.cli(actor, "show")["clan"]
            self.assertEqual(clan["members"], {"11": "owner", "22": "deputy"})
            self.assertEqual(clan["rank"], clan["members"][actor])
        self.cli("22", "invite", "33")
        self.assertEqual([i["sender"] for i in self.do("33 show")["invitations"]], ["22"])

    def test_membership_update_missing_target_and_recovery(self):
        for cmd in ("11 create Sample", "11 invite 22", "22 join 1", "22 leave"):
            self.do(cmd)
        before = self.cli("11", "show")
        self.assertEqual(before["clan"]["members"], {"11": "owner"})
        for target in ("22", "99"):  # Departed and never enrolled.
            previous = self.do(target + " show")
            with self.assertRaisesRegex(ValueError, "not in this clan"):
                self.do("11 promote " + target)
            self.assertEqual(self.cli(target, "show"), previous)
            self.assertIsNone(previous["clan"])
        self.assertEqual(self.cli("11", "show"), before)
        self.cli("11", "invite", "22")
        self.cli("22", "join", "1")
        self.assertEqual(self.do("22 show")["clan"]["rank"], "member")

    def test_membership_update_retry_preserves_pending_invite(self):
        for cmd in ("11 create Sample", "11 invite 22", "22 join 1",
                    "11 promote 22", "22 invite 33"):
            self.do(cmd)
        roles = ("11", "22", "33")
        before = [self.do(actor + " show") for actor in roles]
        self.assertEqual(len(before[2]["invitations"]), 1)
        # A retried promotion must roll back any provisional invitation removal.
        for _ in range(2):
            with self.assertRaisesRegex(ValueError, "rank unchanged"):
                self.do("11 promote 22")
            self.assertEqual([self.cli(actor, "show") for actor in roles], before)
        joined = self.cli("33", "join", "1")
        self.assertEqual(joined["clan"]["members"],
                         {"11": "owner", "22": "deputy", "33": "member"})
        self.assertEqual(joined["invitations"], [])

    def test_membership_update_rank_cycle_requires_new_decision(self):
        for cmd in ("11 create Sample", "11 invite 22", "22 join 1",
                    "11 promote 22", "22 invite 33"):
            self.do(cmd)
        old = self.cli("11", "show")
        self.cli("11", "demote", "22")
        self.cli("11", "promote", "22")
        self.cli("22", "invite", "33")
        fresh = self.cli("11", "show")
        self.assertEqual(old["clan"], fresh["clan"])
        invitation = self.do("33 show")
        self.assertEqual(len(invitation["invitations"]), 1)
        with self.assertRaisesRegex(ValueError, "Social state changed"):
            social.perform(self.db, "11", "demote", "22", expected_view=("11", old))
        self.assertEqual(self.cli("11", "show"), fresh)
        self.assertEqual(self.cli("33", "show"), invitation)
        social.perform(self.db, "11", "demote", "22", expected_view=("11", fresh))
        self.assertEqual(self.cli("22", "show")["clan"]["rank"], "member")
        self.assertEqual(self.cli("33", "show")["invitations"], [])
        with self.assertRaisesRegex(ValueError, "officer required"):
            self.do("22 invite 33")

    def test_schema_user_version_fast_path_and_legacy_readonly(self):
        import os
        import sqlite3
        from contextlib import closing
        self.do("11 unblock 22")
        self.assertEqual(self.do("11 show")["revisions"], {})
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 1)
            conn.execute("PRAGMA user_version=0")
            conn.commit()
        os.chmod(self.db, 0o444)
        try:
            self.assertEqual(self.do("11 show")["friends"], [])
        finally:
            os.chmod(self.db, 0o666)
        self.do("11 request 22")
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 1)
        self.assertEqual(self.do("22 show")["incoming"], ["11"])
