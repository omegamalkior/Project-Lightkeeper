"""A quest step and its reward must be durable together: the real quest engine and the real rewards on a disposable
store. Synthetic data only. -A"""
from copy import deepcopy
import os
import unittest
from unittest.mock import Mock, patch

from _quest_fixture import ROLE, QuestCase
from test_rewards_audit import make_tables

OTHER = "1002"


class QuestAwardTests(QuestCase):
    CHARACTER = {
        "quests": {}, "questsDone": {}, "teamExp": 8, "items": {"13": 4}, "pub_info": {"teamLevel": 1},
        "weapons": {"equipped": {"weaponID": "original"}}, "equips": {"one": {"slot": "equipped"}},
    }

    def world(self):
        return make_tables()

    def login(self):
        self.enterContext(patch.object(self.gate, "weapon_record", side_effect=lambda uid, weapon, now: {"weaponID": weapon}))
        if OTHER not in self.gate.DB.avatars():
            self.gate.DB.add_avatar({"roleid": OTHER, "teamExp": 3})
        self.other = deepcopy(self.gate.DB.avatars()[OTHER])
        at_login = self.actor.rewards.props({"Role_roleData": {"one": {"equips": {}}}, "Backpack_weaponData": {}})
        self.actor.weapons = at_login["Backpack_weaponData"]

    def setUp(self):
        super().setUp()
        self.reward = self.graph["NodeData"]["two"]["Param"]
        self.reward["reward"] = ["limited"]
        self.start()
        self.hit("one")
        self.gate.DB.save()
        self.actor.entity_call.reset_mock()
        self.commits.clear()

    def paid(self, character):
        """Whether the character has what the reward of the step holds."""
        return len(character["weapons"]) > 1

    def assert_paid_once(self, count=2):
        saved = self.gate.GateDb(self.path).avatars()
        a = saved[ROLE]
        self.assertEqual(saved[OTHER], self.other)
        self.assertIn(self.key, a["questsDone"])
        self.assertNotIn(self.key, a["quests"])
        self.assertEqual(len(a["weapons"]), count)
        # 8 + 4 XP: the second level, and it is the last one of the fixture (what is over goes to the season).
        self.assertEqual((a["teamLevel"], a["pub_info"]["teamLevel"]), (2, 2))
        self.assertEqual(a["rewardCounts"]["lifeCounts"]["7"][0], 1)
        self.assertEqual(a["items"], {"13": 5})

    def test_two_awards_and_the_step_in_the_same_write(self):
        self.reward["reward"].append("fixed_perk")
        self.hit("two")
        self.hit("two")
        self.assertTrue(self.commits)
        for written in self.commits:  # never the reward without the step, or the step without the reward
            self.assertTrue(self.paid(written))
            self.assertEqual(len(written["weapons"]), 3)
            self.assertNotEqual(written["quests"].get(self.key, {}).get("node"), "two")
        self.assert_paid_once(3)
        calls = self.calls("")
        self.assertEqual(calls.count("Item.OnReceiveItems"), 1)
        self.assertEqual(calls.count("Task.EndTaskNodeFromServer"), 1)
        self.assertEqual(calls.count("Task.TaskSuccess"), 1)

    def test_save_refused_then_other_character_saves(self):
        before, on_disk = deepcopy(self.gate.DB.avatars()), self.path.read_bytes()
        with patch.object(os, "replace", side_effect=OSError("fixture write failed")):
            with self.assertRaisesRegex(OSError, "fixture write failed"):
                self.hit("two")
        # Nothing of it is kept: neither the reward nor the step, and the client is not told that the step is over.
        self.assertEqual(self.path.read_bytes(), on_disk)
        self.assertEqual(self.gate.DB.avatars(), before)
        self.assertEqual(self.commits, [])
        self.assertEqual(self.calls(), [])
        self.gate.DB.avatars()[OTHER]["teamExp"] += 1
        self.gate.DB.save()
        self.assertEqual(self.saved(), before[ROLE])
        self.gate.DB.avatars()[OTHER]["teamExp"] -= 1
        self.gate.DB.save()
        self.hit("two")
        self.assert_paid_once()
        self.assertEqual(self.calls().count("Task.EndTaskNodeFromServer"), 1)

    @unittest.expectedFailure
    def test_save_refused_tells_nothing_and_leaves_no_ghost_items(self):
        # Known gap of the merged code (notes/tests-2.md): a reward that is given inside gate.DB.whole() is shown to the
        # client and put into the session's bags before the write at the end of whole(). When that write fails, the store
        # takes the character back, but not the bags, the weapons of the session or what the client was told (the things,
        # and the team level that came with them).
        refreshed = []
        self.actor.combat.props = lambda: refreshed.append(len(self.commits)) or {}
        bags, weapons = deepcopy(self.actor.rewards.bags), set(self.actor.weapons)
        with patch.object(os, "replace", side_effect=OSError("fixture write failed")):
            with self.assertRaisesRegex(OSError, "fixture write failed"):
                self.hit("two")
        self.assertEqual((refreshed, self.calls("")), ([], []))
        self.assertEqual(self.actor.rewards.bags, bags)
        self.assertEqual(set(self.actor.weapons), weapons)

    def test_step_notice_failure_does_not_lose_grant(self):
        told = self.actor.entity_call

        def notify(name, *args, **kwargs):
            if name == "Task.EndTaskNodeFromServer":
                raise OSError("synthetic display failure")
            told(name, *args, **kwargs)

        self.actor.entity_call = notify
        with self.assertRaisesRegex(OSError, "synthetic display failure"):
            self.hit("two")
        self.actor.entity_call = told
        # It was saved before the client was told, with the step: nothing is lost and nothing comes twice.
        saved = self.saved()
        self.assertTrue(self.paid(saved))
        self.assertEqual(saved["quests"][self.key], {"node": "end", "done": [7, 3]})
        self.assertIn("Backpack.BagItemChanged", self.calls(""))  # the bags were shown before the failure
        self.assertFalse(any(self.actor.rewards.moved.values()))  # and nothing of them still waits
        self.hit("two")
        self.assertEqual(len(self.saved()["weapons"]), 2)
        self.assertTrue(set(self.actor.avatar["weapons"]).issubset(self.actor.weapons))
        self.start()  # the quest ends when he arrives the next time
        self.assert_paid_once()
        self.assertEqual(self.calls("").count("Item.OnReceiveItems"), 1)

    def test_exhausted_limit_still_saves_step(self):
        self.actor.avatar["rewardCounts"]["lifeCounts"]["7"] = [1, 0]
        self.hit("two")
        a = self.saved()
        self.assertIn(self.key, a["questsDone"])
        self.assertNotIn(self.key, a["quests"])
        self.assertEqual((len(a["weapons"]), a["teamExp"], a["items"]), (1, 8, {"13": 4}))
        self.assertNotIn("Item.OnReceiveItems", self.calls(""))

    def test_direct_give_rolls_back_on_save_failure(self):
        # Direct Rewards.give must roll back avatar, bags, weapons, and notices on OSError. -G
        before_roles = deepcopy(self.gate.DB.avatars())
        before_bags = deepcopy(self.actor.rewards.bags)
        before_weapons = deepcopy(self.actor.weapons)
        with patch.object(os, "replace", side_effect=OSError("fixture write failed")):
            with self.assertRaisesRegex(OSError, "fixture write failed"):
                self.actor.rewards.give("limited")
        self.assertEqual(self.gate.DB.avatars(), before_roles)
        self.assertEqual(self.actor.rewards.bags, before_bags)
        self.assertEqual(self.actor.weapons, before_weapons)
        self.assertEqual((self.calls(""), self.commits), ([], []))
        self.actor.rewards.give("limited")
        self.assertTrue(self.paid(self.saved()))
        self.assertTrue(all(self.paid(written) for written in self.commits))

    def test_cross_space_teleport_grants_reward_with_the_journey(self):
        # A TaskTeleport to another place and its reward are one write; the quest ends when he is there. -G
        node = self.graph["NodeData"]["two"]
        node["Type"] = "TaskTeleport"
        node["Param"].update(guideTargetSpaceNo=9, position=[1, 2, 3])
        self.forget_tables()
        self.actor.enter_space = Mock()
        self.q.travel(self.task, node)
        self.actor.enter_space.assert_called_once_with(9, [1, 2, 3], 0.0)
        self.assertEqual(len(self.commits), 1)
        self.assertTrue(self.paid(self.commits[0]))
        self.assertEqual(self.commits[0]["quests"][self.key], {"node": "end", "done": [7, 3]})
        self.assertIn("Item.OnReceiveItems", self.calls(""))
        self.actor.spaceno = 9
        self.start()
        self.assert_paid_once()

    def test_non_numeric_quest_keys_do_not_crash_session(self):
        # Malformed non-numeric quest or questsDone keys must be skipped safely. -G
        self.actor.avatar["quests"]["bad_key"] = {"node": "two", "done": []}
        self.actor.avatar["questsDone"]["legacy_text"] = 1
        props = self.q.props()
        self.assertNotIn("legacy_text", props["Task_finishedTaskRecord"])
        self.assertFalse(self.q.can_guide("bad_key"))
        self.start()
        self.q.choices(b"npc")
        self.q.event("ChangeEquip")
        self.assertEqual(self.q.everybody(), {})
        self.assertEqual(self.q.moved(1), {})
        self.actor.commissions.take(1001)
        self.hit("two")
        self.assert_paid_once()
        self.assertEqual(self.saved()["quests"], {"bad_key": {"node": "two", "done": []}})
        self.assertEqual(self.saved()["questsDone"]["legacy_text"], 1)

    def test_missing_mod_and_none_gear_artifact_return_safely(self):
        # Missing WeaponModuleData returns None cleanly; new_artifact handles gear=None and small attr pools. -G
        import rewards
        self.assertIsNone(rewards.new_mod(999999))
        self.assertIsNone(rewards.new_artifact(999999, None))
        self.tables.update({
            "ArtifactModuleLaunchData": {"1": {"id": 101, "itemID": 20, "attrPoolID": "p1", "quality": 4}},
            "ArtifactAttrPoolLaunchData": {"p1": {"a": {"attributeID": 1, "weight": 1}}},
            "ArtifactAttrIntervalRandomData": {"1": {"level": 1, "mid": 5, "std": 1, "low": 1, "high": 10}},
        })
        self.forget_tables()
        art = rewards.new_artifact(20, None)
        self.assertIsNotNone(art)
        self.assertEqual(art["level"], 1)
        self.assertEqual(set(art["randAttr"]), {1})


if __name__ == "__main__":
    unittest.main()
