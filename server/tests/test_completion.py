"""Local completion contract. No client, profile files or server imports."""
import copy
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from completion_profile import CompletionProfile, SharedCompletion
from completion_update import advance, update_completion


SHAPE = {"achievement": {"badge": {"count": 0, "earned": False}},
         "collection": {"seen": False}, "triumph": {"claimed": False}}
FIRST = {"achievement": {"badge": {"count": 1, "earned": True}}}


class CompletionTests(unittest.TestCase):
    def setUp(self):
        # Only the adapter contract is mocked. The separate peer check runs
        # the same sequences with the real transactional store.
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
        self.assertTrue(self.record.apply({"collection": {"seen": True},
                                           "triumph": {"claimed": True}}))
        self.assertFalse(self.record.apply(SHAPE))
        self.assertEqual(self.saved, dict(FIRST, collection={"seen": True},
                                          triumph={"claimed": True}))

    def test_empty_update_does_not_consume_receipt(self):
        self.assertFalse(self.record.apply({}, receipt="a"))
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

    def test_reward_requires_a_declared_flag(self):
        rewards = Mock()
        for path in ((), ("triumph",), ("triumph", "other"),
                     ("achievement", "badge", "count")):
            with self.assertRaises(ValueError):
                self.record.claim_reward(path, receipt="earn", amount=3,
                                         rewards=rewards, credit=Mock())
        rewards.assert_not_called()

    def test_one_reward_callback_binds_the_role_and_receipt(self):
        draft = Mock()
        section = {"kept": 1}
        draft.system.return_value = section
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
        draft.system.assert_called_once_with("triumph")
        draft.claim.assert_called_once_with("completion", "earn")
        self.assertEqual(section, {"kept": 1, "claimed": True})
        credit.assert_called_once_with(draft, 3)


if __name__ == "__main__":
    unittest.main()
