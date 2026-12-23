"""Local synthetic roles only. Each CLI call opens a new process."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))
import social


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
            [sys.executable, "-I", "-B", str(SERVER / "social.py"), "--db", str(self.db), *args],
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
