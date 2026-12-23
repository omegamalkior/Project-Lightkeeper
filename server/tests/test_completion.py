"""Permanent completion contract and storage tests. Disposable records only."""
import concurrent.futures
import copy
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from completion_profile import CompletionProfile, SharedCompletion
from completion_update import advance, update_completion
from progress import Conflict, InvalidSave, Profile
from progress.game import CharacterStore, GameProfile, _credit


SHAPE = {"achievement": {"badge": {"count": 0, "earned": False}},
         "collection": {"seen": False}, "triumph": {"claimed": False}}
FIRST = {"achievement": {"badge": {"count": 1, "earned": True}}}
SECOND = {"achievement": {"badge": {"count": 2}}}
FINISH = {"collection": {"seen": True}, "triumph": {"claimed": True}}

CLAIM_FIELDS = {"triumph": {"group": {"claimed": False}}}
CLAIM_FLAG = ("triumph", "group", "claimed")
CLAIMED = {"triumph": {"group": {"claimed": True}}}


def synthetic_credit(draft, amount):
    counter = draft.system("synthetic")
    counter["value"] = counter.get("value", 0) + amount
    return True


class CompletionContractTests(unittest.TestCase):
    def setUp(self):
        self.saved = {}
        self.receipts = set()
        self.profile = Mock()
        self.profile.apply_once.side_effect = self.apply_once
        self.profile.transact.side_effect = self.transact
        self.record = SharedCompletion(self.profile, "first", SHAPE)

    def transact(self, role, edit):
        self.assertEqual(role, "first")
        staged = copy.deepcopy(self.saved)
        draft = Mock()
        draft.system.side_effect = lambda key: staged.setdefault(key, {})
        if not edit(draft):
            return False
        self.saved = staged
        return True

    def apply_once(self, role, system, receipt, edit):
        self.assertEqual(system, "completion")
        if receipt in self.receipts or not self.transact(role, edit):
            return False
        self.receipts.add(receipt)
        return True

    def test_first_award_and_partial_update(self):
        self.assertTrue(self.record.apply(FIRST, receipt="first"))
        self.assertTrue(self.record.apply(FINISH))
        self.assertFalse(self.record.apply(SHAPE))
        self.assertEqual(self.saved, dict(FIRST, **FINISH))

    def test_empty_update_does_not_consume_receipt(self):
        self.assertFalse(self.record.apply({}, receipt="a"))
        for bad in ("", "   ", True, 0, -1):
            with self.assertRaises(ValueError):
                self.record.apply({}, receipt=bad)
        with self.assertRaises(ValueError):
            self.record.apply({"achievement": {}}, receipt="a")
        with self.assertRaises(ValueError):
            self.record.apply({"achievement": {"badge": {}}}, receipt="a")
        self.assertFalse(self.receipts)
        self.assertFalse(self.saved)
        self.assertTrue(self.record.apply(FIRST, receipt="a"))

    def test_valid_no_change_still_reserves_receipt(self):
        self.assertTrue(self.record.apply(FIRST))
        self.assertFalse(self.record.apply(FIRST, receipt="new"))
        self.assertIn("new", self.receipts)
        self.assertFalse(self.record.apply({"achievement": {"badge": {"count": 9}}},
                                           receipt="new"))
        self.assertEqual(self.saved, FIRST)

    def test_zero_and_false_are_not_first_awards(self):
        self.assertFalse(self.record.apply(SHAPE))
        self.assertEqual(self.saved, {})
        self.assertFalse(self.record.apply(SHAPE, receipt="neutral"))
        self.assertIn("neutral", self.receipts)
        self.assertFalse(self.record.apply(FIRST, receipt="neutral"))
        self.assertTrue(self.record.apply(FIRST, receipt="real"))

    def test_bad_second_section_rolls_back_first(self):
        for invalid in ({"claimed": 1}, {"typo": True}):
            with self.assertRaises((ValueError, KeyError)):
                self.record.apply(dict(FIRST, triumph=invalid), receipt="x")
            self.assertEqual(self.saved, {})
            self.assertFalse(self.receipts)

    def test_template_is_never_an_award(self):
        shape = {"count": 99, "earned": True}
        self.assertEqual(advance({}, {"count": 1}, shape=shape), {"count": 1})
        self.assertEqual(advance({"count": 5}, {}), {"count": 5})
        self.assertEqual(advance({}, {"count": 0, "earned": False}, shape=shape), {})
        with self.assertRaises(KeyError):
            advance({"hidden": 1}, {"hidden": 2}, shape=shape)
        with self.assertRaises(KeyError):
            advance({}, {"count": 1})
        with self.assertRaises(ValueError):
            advance({"count": True}, {"count": 1}, shape=shape)
        with self.assertRaises(ValueError):
            advance({}, {"count": -1}, shape=shape)

    def test_legacy_transaction_keeps_unknown_data(self):
        storage = Mock()
        storage.data = {"avatars": {"first": {"extra": [1]}, "other": {}}}
        storage.transact.side_effect = lambda edit: edit(storage.data)
        legacy = CompletionProfile(storage, "first", SHAPE)
        self.assertTrue(legacy.apply(FIRST))
        self.assertFalse(legacy.apply(FIRST))
        self.assertTrue(update_completion(storage, "first", "collection",
                                          {"seen": True}, shape=SHAPE["collection"]))
        self.assertEqual(storage.data["avatars"]["first"]["extra"], [1])
        self.assertEqual(storage.data["avatars"]["other"], {})
        with self.assertRaises(RuntimeError):
            update_completion(object(), "first", "collection", {"seen": True})

    def test_reward_validation_rejects_bad_arguments(self):
        rewards = Mock()
        for path in ((), ("triumph",), ("triumph", "other"),
                     ("achievement", "badge", "count")):
            with self.assertRaises(ValueError):
                self.record.claim_reward(path, receipt="earn", amount=3,
                                         rewards=rewards, credit=Mock())
        for amount in (0, -3, True, False, "3", None):
            with self.assertRaises(ValueError):
                self.record.claim_reward(("triumph", "claimed"), receipt="earn",
                                         amount=amount, rewards=rewards, credit=Mock())
        for bad_section in ("", "   ", "completion", "triumph"):
            with self.assertRaises(ValueError):
                self.record.claim_reward(("triumph", "claimed"), receipt="earn",
                                         amount=3, rewards=rewards, credit=Mock(),
                                         reward_system=bad_section)
        with self.assertRaises(TypeError):
            self.record.claim_reward(("triumph", "claimed"), receipt="earn",
                                     amount=3, rewards=rewards, credit=None)
        rewards.assert_not_called()

    def test_optional_rewards_adapter_binds_role_receipt_and_guards_existing_amount(self):
        sections = {"triumph": {"kept": 1}}
        draft = Mock()
        draft.system.side_effect = lambda name: sections.setdefault(name, {})
        draft.claim.return_value = True
        credit = Mock(return_value=True)

        def rewards(profile, grant):
            self.assertIs(profile, self.profile)

            def award(role, key, amount):
                self.assertEqual((role, key, amount), ("first", "earn", 3))
                return grant(draft, amount)

            return Mock(award=award)

        result = self.record.claim_reward(("triumph", "claimed"), receipt="earn",
                                          amount=3, rewards=rewards, credit=credit)
        self.assertTrue(result)
        draft.claim.assert_called_once_with("completion", "earn")
        self.assertEqual(sections["triumph"], {"kept": 1, "claimed": True})
        credit.assert_called_once_with(draft, 3)

        # Existing payout amount without a receipt must block a second credit.
        sections = {"triumph": {"kept": 1}, "loot": {"earn": 3}}
        credit.reset_mock()
        draft.claim.reset_mock()
        result = self.record.claim_reward(("triumph", "claimed"), receipt="earn",
                                          amount=3, rewards=rewards, credit=credit)
        self.assertFalse(result)
        credit.assert_not_called()
        draft.claim.assert_not_called()
        self.assertEqual(sections["triumph"], {"kept": 1})


class CompletionStorageTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="completion-test-")))
        self.path = self.folder / "isolated.json"
        self.db = CharacterStore(self.path)
        self.db.add_avatar({"roleid": "11", "other": {"kept": True}})
        self.db.add_avatar({"roleid": "22"})
        self.profile = self.db.profile
        self.record = SharedCompletion(self.profile, "11", SHAPE)

    def reopen(self):
        return CharacterStore(self.path)

    def test_blank_read_and_first_award(self):
        before = self.path.read_bytes()
        self.assertEqual(self.record.read(), {k: {} for k in SHAPE})
        self.assertEqual(before, self.path.read_bytes())
        self.assertTrue(self.record.apply(FIRST, receipt="one"))
        self.assertEqual(self.record.read()["achievement"], FIRST["achievement"])

    def test_legacy_transaction_does_not_replace_an_avatar(self):
        record = CompletionProfile(self.db, "11", SHAPE)
        self.assertEqual(record.read(), {k: {} for k in SHAPE})
        self.assertTrue(record.apply(FIRST))
        before = self.path.read_bytes()
        with self.assertRaises(ValueError):
            self.db.add_avatar({"roleid": "11"})
        self.assertFalse(record.apply(FIRST))
        self.assertEqual(before, self.path.read_bytes())
        for key, values in FINISH.items():
            self.assertTrue(update_completion(self.db, "11", key, values, shape=SHAPE[key]))
        fresh = self.reopen()
        self.assertEqual(CompletionProfile(fresh, "11", SHAPE).read(), dict(FIRST, **FINISH))
        self.assertEqual(fresh.avatars()["11"]["other"], {"kept": True})
        self.assertEqual(CompletionProfile(fresh, "22", SHAPE).read(), {k: {} for k in SHAPE})

    def test_neutral_first_event(self):
        before = self.path.read_bytes()
        self.assertFalse(self.record.apply(SHAPE))
        self.assertEqual(before, self.path.read_bytes())
        self.assertFalse(self.record.apply(SHAPE, receipt="neutral"))
        fresh = self.reopen()
        record = SharedCompletion(fresh.profile, "11", SHAPE)
        self.assertEqual(record.read(), {k: {} for k in SHAPE})
        self.assertTrue(fresh.profile.read("11").claimed("completion", "neutral"))
        self.assertFalse(record.apply(FIRST, receipt="neutral"))
        self.assertTrue(record.apply(FIRST, receipt="first"))

    def test_interleaved_quest_and_season_saves(self):
        avatar = self.db.avatars()["11"]
        avatar.update(quests={"101": {"step": 1}}, questsDone={"99": 1}, topTask=101, showedSeasonID=1)
        self.db.save()
        self.assertTrue(self.record.apply(FIRST, receipt="one"))
        self.assertIs(avatar, self.db.avatars()["11"])
        self.assertEqual(avatar["quests"], {"101": {"step": 1}})
        avatar["quests"]["101"]["step"] = 2
        avatar["questsDone"]["101"] = 1
        avatar["showedSeasonID"] = 6
        self.db.save()
        self.assertTrue(self.record.apply(FINISH, receipt="finish"))
        fresh = self.reopen()
        row = fresh.avatars()["11"]
        self.assertEqual(row["quests"], {"101": {"step": 2}})
        self.assertEqual(row["questsDone"], {"99": 1, "101": 1})
        self.assertEqual(row["topTask"], 101)
        self.assertEqual(row["showedSeasonID"], 6)
        self.assertEqual(SharedCompletion(fresh.profile, "11", SHAPE).read(), dict(FIRST, **FINISH))
        self.assertTrue(fresh.profile.read("11").claimed("completion", "one"))
        self.assertNotIn("quests", fresh.avatars()["22"])

    def test_empty_nested_does_not_reserve(self):
        before = self.path.read_bytes()
        with self.assertRaises(ValueError):
            self.record.apply({"achievement": {"badge": {}}}, receipt="one")
        self.assertEqual(before, self.path.read_bytes())
        self.assertFalse(self.profile.read("11").claimed("completion", "one"))
        self.assertTrue(self.record.apply(FIRST, receipt="one"))

    def test_unchanged_then_conflicting_replay(self):
        self.assertTrue(self.record.apply(FIRST, receipt="one"))
        first = self.path.read_bytes()
        self.assertFalse(self.record.apply(FIRST))
        self.assertEqual(first, self.path.read_bytes())
        with patch("progress.store._replace", side_effect=OSError("injected")):
            with self.assertRaises(OSError):
                self.record.apply(FIRST, receipt="second")
        self.assertFalse(self.profile.read("11").claimed("completion", "second"))
        self.assertEqual(first, self.path.read_bytes())
        self.assertFalse(self.record.apply(FIRST, receipt="second"))
        before = self.path.read_bytes()
        fresh = self.reopen().profile
        self.assertTrue(fresh.read("11").claimed("completion", "second"))
        self.assertFalse(SharedCompletion(fresh, "11", SHAPE).apply(SECOND, receipt="second"))
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual(SharedCompletion(fresh, "11", SHAPE).read()["achievement"],
                         FIRST["achievement"])

    def test_partial_failure_replay_across_processes(self):
        stale = SharedCompletion(self.reopen().profile, "11", SHAPE)
        self.assertTrue(self.record.apply(FIRST, receipt="one"))
        before = self.path.read_bytes()
        with self.assertRaises(Conflict):
            stale.apply(FIRST, receipt="stale")
        with self.assertRaises(ValueError):
            self.db.add_avatar({"roleid": "11"})
        with self.assertRaises(ValueError):
            self.record.apply(dict(SECOND, triumph={"claimed": 1}), receipt="finish")
        with patch("progress.store._replace", side_effect=OSError("injected")):
            with self.assertRaises(OSError):
                self.record.apply(FINISH, receipt="finish")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertFalse(self.profile.read("11").claimed("completion", "finish"))
        self.assertTrue(self.record.apply(FINISH, receipt="finish"))
        saved = self.path.read_bytes()
        script = """
import sys
sys.path.insert(0, sys.argv[1])
from test_completion import CharacterStore, SharedCompletion, SHAPE, FIRST, SECOND, FINISH
db = CharacterStore(sys.argv[2])
rec = SharedCompletion(db.profile, "11", SHAPE)
assert rec.read() == dict(FIRST, **FINISH)
assert SharedCompletion(db.profile, "22", SHAPE).read() == {k: {} for k in SHAPE}
assert db.avatars()["11"]["other"] == {"kept": True}
for r in ("one", "finish"):
    assert db.profile.read("11").claimed("completion", r)
    assert not rec.apply(SECOND, receipt=r)
"""
        subprocess.run([sys.executable, "-IB", "-c", script, str(Path(__file__).resolve().parent),
                        str(self.path)], timeout=60, check=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(saved, self.path.read_bytes())

    def test_corrupt_primary_recovery_and_exact_replay(self):
        self.assertTrue(self.record.apply(FIRST, receipt="one"))
        self.assertTrue(self.record.apply(SECOND, receipt="two"))
        latest = self.path.read_bytes()
        self.path.write_bytes(b'{"avatars":')
        restored_path = self.folder / "recovered.json"
        recovered = GameProfile.recover_to(self.path, restored_path)
        rec = SharedCompletion(recovered, "11", SHAPE)
        self.assertEqual(rec.read()["achievement"], FIRST["achievement"])
        self.assertFalse(rec.apply(SECOND, receipt="one"))
        self.assertTrue(rec.apply(SECOND, receipt="two"))
        self.assertEqual(restored_path.read_bytes(), latest)


class CompletionJointClaimTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="completion-claim-")))
        self.path = self.folder / "fixture.json"
        db = CharacterStore(self.path)
        db.add_avatar({"roleid": "11"})
        db.add_avatar({"roleid": "22"})

    def claim(self, key="first", pay=synthetic_credit, amount=7):
        profile = CharacterStore(self.path).profile
        return SharedCompletion(profile, "11", CLAIM_FIELDS).claim_reward(
            CLAIM_FLAG, receipt=key, amount=amount, credit=pay)

    def test_one_commit_and_duplicate_ids(self):
        revision = CharacterStore(self.path).profile.revision
        self.assertTrue(self.claim())
        before = self.path.read_bytes()
        self.assertFalse(self.claim())
        self.assertFalse(self.claim("another"))
        self.assertEqual(before, self.path.read_bytes())
        profile = CharacterStore(self.path).profile
        self.assertEqual(profile.revision, revision + 1)
        self.assertEqual(SharedCompletion(profile, "11", CLAIM_FIELDS).read(), CLAIMED)
        view11 = profile.read("11")
        self.assertEqual(view11.system("loot"), {"first": 7})
        self.assertEqual(view11.system("synthetic"), {"value": 7})
        self.assertTrue(view11.claimed("loot", "first"))
        self.assertTrue(view11.claimed("completion", "first"))
        view22 = profile.read("22")
        self.assertFalse(view22.claimed("completion", "first"))
        self.assertFalse(view22.claimed("loot", "first"))
        self.assertEqual(view22.system("synthetic"), {})

    def test_standalone_profile_native_claim(self):
        profile = Profile(self.folder / "standalone")
        profile.register("11")
        rec = SharedCompletion(profile, "11", CLAIM_FIELDS)
        self.assertTrue(rec.claim_reward(CLAIM_FLAG, receipt="first", amount=5, credit=synthetic_credit))
        self.assertFalse(rec.claim_reward(CLAIM_FLAG, receipt="first", amount=5, credit=synthetic_credit))
        view = Profile(self.folder / "standalone").read("11")
        self.assertEqual(view.system("triumph"), CLAIMED["triumph"])
        self.assertEqual(view.system("synthetic"), {"value": 5})
        self.assertEqual(view.system("loot"), {"first": 5})

    def test_refusal_exception_and_failed_replacement(self):
        def refuse(draft, amount):
            synthetic_credit(draft, amount)
            return False

        def non_bool(draft, amount):
            synthetic_credit(draft, amount)
            return 1

        def fail(draft, amount):
            synthetic_credit(draft, amount)
            raise ValueError("synthetic refusal")

        before = self.path.read_bytes()
        self.assertFalse(self.claim(pay=refuse))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertFalse(self.claim(pay=non_bool))
        self.assertEqual(self.path.read_bytes(), before)
        with self.assertRaises(ValueError):
            self.claim(pay=fail)
        self.assertEqual(self.path.read_bytes(), before)
        with patch("progress.store._replace", side_effect=OSError("synthetic")):
            with self.assertRaises(OSError):
                self.claim()
        self.assertEqual(self.path.read_bytes(), before)
        self.assertTrue(self.claim())
        self.assertFalse(self.claim())

    def test_preexisting_claim_is_not_paid_again(self):
        profile = CharacterStore(self.path).profile
        record = SharedCompletion(profile, "11", CLAIM_FIELDS)
        self.assertTrue(record.apply(CLAIMED, receipt="first"))
        before = self.path.read_bytes()
        self.assertFalse(self.claim())
        self.assertFalse(self.claim("other"))
        self.assertEqual(before, self.path.read_bytes())

    def test_malformed_flag_and_empty_id_do_not_pay(self):
        def malformed(draft):
            draft.system("triumph")["group"] = {"claimed": 1}
            return True

        profile = CharacterStore(self.path).profile
        profile.transact("11", malformed)
        before = self.path.read_bytes()
        for key in ("", "   ", "first"):
            with self.assertRaises(ValueError):
                self.claim(key)
        self.assertEqual(before, self.path.read_bytes())

    def test_missing_receipt_with_existing_amount_does_not_pay_again(self):
        # Regression: an existing payout amount without a stored loot receipt
        # must never permit a second credit or flip the permanent claim flag.
        for idx, existing in enumerate((7, 0, None, "legacy")):
            with self.subTest(existing=existing):
                case_path = self.folder / f"missing-receipt-{idx}.json"
                db = CharacterStore(case_path)
                db.add_avatar({"roleid": "11"})

                def seed(draft):
                    draft.system("loot")["first"] = existing
                    draft.system("synthetic")["value"] = 7
                    return True

                self.assertTrue(db.profile.transact("11", seed))
                before = case_path.read_bytes()
                called = []

                def track_credit(draft, amount):
                    called.append(amount)
                    return synthetic_credit(draft, amount)

                rec = SharedCompletion(CharacterStore(case_path).profile, "11", CLAIM_FIELDS)
                self.assertFalse(rec.claim_reward(
                    CLAIM_FLAG, receipt="first", amount=7, credit=track_credit))
                self.assertEqual(called, [])
                self.assertEqual(case_path.read_bytes(), before)
                view = CharacterStore(case_path).profile.read("11")
                self.assertEqual(view.system("synthetic"), {"value": 7})
                self.assertEqual(view.system("triumph"), {})
                self.assertFalse(view.claimed("loot", "first"))
                self.assertFalse(view.claimed("completion", "first"))

    def test_preexisting_loot_receipt_without_flag_is_not_reconciled(self):
        profile = CharacterStore(self.path).profile

        def seed(draft):
            draft.system("loot")["first"] = 7
            return True

        self.assertTrue(profile.apply_once("11", "loot", "first", seed))
        before = self.path.read_bytes()
        self.assertFalse(self.claim())
        self.assertEqual(before, self.path.read_bytes())

    def test_collision_with_unrelated_completion_receipt(self):
        profile = CharacterStore(self.path).profile
        record = SharedCompletion(profile, "11", {"collection": {"seen": False}})
        self.assertTrue(record.apply({"collection": {"seen": True}}, receipt="first"))
        before = self.path.read_bytes()
        self.assertFalse(self.claim())
        self.assertEqual(before, self.path.read_bytes())

    def test_atomic_team_xp_credit_and_missing_completion_receipt_guard(self):
        with patch.dict(os.environ, DRGATE_TEAM_XP_PER_LEVEL="100", DRGATE_TEAM_XP_CURVE=""):
            db = CharacterStore(self.path)
            revision = db.profile.revision
            rec = SharedCompletion(db.profile, "11", CLAIM_FIELDS)
            self.assertTrue(rec.claim_reward(
                CLAIM_FLAG, receipt="triumph:first", amount=125,
                credit=lambda draft, amt: _credit(draft, "triumph:first", amt)))
            self.assertEqual(db.profile.revision, revision + 1)
            reopened = CharacterStore(self.path)
            avatar = reopened.avatars()["11"]
            self.assertEqual((avatar["teamLevel"], avatar["teamExp"]), (2, 25))
            self.assertEqual(reopened.data["team_progress"]["11"]["receipts"], {"triumph:first": 125})
            self.assertEqual(SharedCompletion(reopened.profile, "11", CLAIM_FIELDS).read(), CLAIMED)

            # Pre-existing team XP receipt on role 22 (with no completion/loot receipt)
            # must prevent a second credit and leave the claim flag untouched.
            self.assertTrue(reopened.award_team_xp("22", "triumph:first", 40))
            before = self.path.read_bytes()
            rec22 = SharedCompletion(CharacterStore(self.path).profile, "22", CLAIM_FIELDS)
            self.assertFalse(rec22.claim_reward(
                CLAIM_FLAG, receipt="triumph:first", amount=40,
                credit=lambda draft, amt: _credit(draft, "triumph:first", amt)))
            self.assertEqual(self.path.read_bytes(), before)
            self.assertEqual(rec22.read(), {"triumph": {}})

    def test_reserved_gameplay_sections_rejected(self):
        before = self.path.read_bytes()
        for name in ("avatar", "missions", "team", "equipment"):
            with self.subTest(section=name):
                with self.assertRaises(ValueError):
                    SharedCompletion(CharacterStore(self.path).profile, "11", {name: {"claimed": False}})
                rec = SharedCompletion(CharacterStore(self.path).profile, "11", CLAIM_FIELDS)
                with self.assertRaises(ValueError):
                    rec.claim_reward(CLAIM_FLAG, receipt="r1", amount=5,
                                     credit=synthetic_credit, reward_system=name)
        self.assertEqual(self.path.read_bytes(), before)

    def test_apply_resets_changed_across_callback_retries(self):
        state = {}

        class RetryingProfile:
            def transact(self, role, edit):
                # First attempt advances empty state; second attempt sees it already applied.
                d1 = SimpleNamespace(system=lambda k: state.setdefault(k, {}))
                self.first_result = edit(d1)
                d2 = SimpleNamespace(system=lambda k: state.setdefault(k, {}))
                return edit(d2)

        rp = RetryingProfile()
        rec = SharedCompletion(rp, "11", SHAPE)
        self.assertFalse(rec.apply(FIRST))
        self.assertTrue(rp.first_result)

    def test_noext_sidecar_recovery_and_stale_season_retry_compatibility(self):
        noext = self.folder / "lightkeeper-progress"
        db = CharacterStore(noext)
        db.add_avatar({"roleid": "11", "showedSeasonID": 0})
        held = db.avatars()["11"]
        db.save()

        peer = CharacterStore(noext)
        rec = SharedCompletion(peer.profile, "11", CLAIM_FIELDS)
        self.assertTrue(rec.claim_reward(CLAIM_FLAG, receipt="c1", amount=9, credit=synthetic_credit))
        # Stale direct save advancing only showedSeasonID must preserve completion state & receipts.
        held["showedSeasonID"] = 6
        self.assertTrue(db.save())
        latest = noext.read_bytes()
        self.assertTrue((self.folder / "lightkeeper-progress.previous-noext").exists())
        fresh = CharacterStore(noext)
        self.assertEqual(fresh.avatars()["11"]["showedSeasonID"], 6)
        self.assertEqual(SharedCompletion(fresh.profile, "11", CLAIM_FIELDS).read(), CLAIMED)
        self.assertTrue(fresh.profile.read("11").claimed("completion", "c1"))
        self.assertTrue(fresh.profile.read("11").claimed("loot", "c1"))

        noext.write_bytes(b'{"avatars":')
        restored_path = self.folder / "restored-noext.json"
        recovered = GameProfile.recover_to(noext, restored_path)
        self.assertEqual(SharedCompletion(recovered, "11", CLAIM_FIELDS).read(), CLAIMED)
        self.assertNotEqual(restored_path.read_bytes(), latest)

    def test_concurrent_claim_single_payout_and_invalid_credit_rollback(self):
        db = CharacterStore(self.path)
        rec = SharedCompletion(db.profile, "11", CLAIM_FIELDS)
        before = self.path.read_bytes()

        def nan_credit(draft, amt):
            draft.system("synthetic")["v"] = float("nan")
            return True

        def cyclic_credit(draft, amt):
            loop = {}
            loop["self"] = loop
            draft.system("synthetic")["v"] = loop
            return True

        def intkey_credit(draft, amt):
            draft.system("synthetic")[1] = amt
            return True

        for bad_credit in (nan_credit, cyclic_credit, intkey_credit):
            with self.assertRaises(InvalidSave):
                rec.claim_reward(CLAIM_FLAG, receipt="bad", amount=5, credit=bad_credit)
            self.assertEqual(self.path.read_bytes(), before)
            self.assertFalse(db.profile.read("11").claimed("completion", "bad"))
            self.assertFalse(db.profile.read("11").claimed("loot", "bad"))

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(
                lambda _: rec.claim_reward(CLAIM_FLAG, receipt="race", amount=11, credit=synthetic_credit),
                range(16)))
        self.assertEqual(results.count(True), 1)
        self.assertEqual(results.count(False), 15)
        self.assertEqual(CharacterStore(self.path).profile.read("11").system("synthetic"), {"value": 11})


if __name__ == "__main__":
    unittest.main()
