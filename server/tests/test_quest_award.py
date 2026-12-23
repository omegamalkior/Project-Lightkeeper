"""A quest transition and its reward must be durable together. Synthetic data only. -A"""
import json
import runpy
import unittest
from copy import deepcopy
from pathlib import Path


def fixture(file, name):
    cls = runpy.run_path(str(Path(__file__).with_name(file)))[name]
    test = cls()
    test.setUp()
    return test


class QuestAwardTests(unittest.TestCase):
    def setUp(self):
        self.q = fixture("test_quest_transitions.py", "QuestTransitionTests")
        self.loot = fixture("test_pickup.py", "Pickups")
        self.store = self.loot.store
        self.actor = actor = self.loot.rewards.session
        actor.avatar.update(self.q.actor.avatar)
        actor.dungeon, actor.spaceno = False, 1
        actor.quests, actor.rewards = self.q.q, self.loot.rewards
        self.q.actor = self.q.q.session = actor
        self.q.store.save = self.store.save
        self.reward = self.q.graph["NodeData"]["two"]["Param"]
        self.reward["reward"] = ["drop"]
        self.q.start()
        self.q.hit("one")
        self.loot.notices.clear()
        self.store.writes = 0

    def assert_paid_once(self, count=2):
        saved = json.loads(self.store.saved)
        a = saved["A"]
        self.assertEqual(saved["B"], self.loot.other)
        self.assertIn(self.q.key, a["questsDone"])
        self.assertNotIn(self.q.key, a["quests"])
        self.assertEqual(len(a["weapons"]), count)
        self.assertEqual((a["teamLevel"], a["teamExp"], a["pub_info"]["teamLevel"]), (2, 2, 2))
        self.assertEqual(a["rewardCounts"]["lifeCounts"]["7"][0], 1)
        self.assertEqual(a["items"], {"13": 5})

    def test_two_awards_in_first_and_only_write(self):
        self.reward["reward"].append("fixed")
        self.q.hit("two")
        self.q.hit("two")
        self.assertEqual(self.store.writes, 1)
        self.assert_paid_once(3)
        calls = [args[0] for args in self.loot.notices]
        self.assertEqual(calls.count("Item.OnReceiveItems"), 1)
        self.assertLess(calls.index("Task.EndTaskNodeFromServer"), calls.index("Item.OnReceiveItems"))

    def test_save_refused_then_other_character_saves(self):
        refreshed = []
        self.actor.combat.props = lambda: refreshed.append(self.store.writes) or {}
        before = deepcopy(self.store.roles)
        self.store.interrupt = True
        with self.assertRaises(OSError):
            self.q.hit("two")
        self.assertEqual(self.store.roles, before)
        self.assertEqual((refreshed, self.loot.notices), ([], []))
        self.store.interrupt = False
        self.store.roles["B"]["teamExp"] += 1
        self.store.save()
        self.assertEqual(json.loads(self.store.saved)["A"], before["A"])
        self.store.roles["B"] = deepcopy(self.loot.other)
        self.q.hit("two")
        self.assertEqual(refreshed, [2])
        self.assert_paid_once()

    def test_step_notice_failure_does_not_lose_grant(self):
        def notify(name, *args, **kwargs):
            if name == "Task.EndTaskNodeFromServer":
                raise OSError("synthetic display failure")
            self.loot.notice(name, *args, **kwargs)

        self.actor.entity_call = notify
        with self.assertRaisesRegex(OSError, "synthetic display failure"):
            self.q.hit("two")
        self.actor.entity_call = self.loot.notice
        self.q.hit("two")
        self.assertEqual(self.store.writes, 1)
        self.assert_paid_once()
        self.assertTrue(set(self.actor.avatar["weapons"]).issubset(self.actor.weapons))

    def test_exhausted_limit_still_saves_step(self):
        self.actor.avatar["rewardCounts"]["lifeCounts"]["7"] = [1, 0]
        self.q.hit("two")
        a = json.loads(self.store.saved)["A"]
        self.assertEqual(self.store.writes, 1)
        self.assertIn(self.q.key, a["questsDone"])
        self.assertEqual((len(a["weapons"]), a["teamExp"], a["items"]), (1, 8, {"13": 4}))

    def test_step_notice_failure_retains_moved_bag_updates(self):
        # Bag-change notifications must survive an end_step error after durable commit. -G
        def notify(name, *args, **kwargs):
            if name == "Task.EndTaskNodeFromServer":
                raise OSError("synthetic display failure")
            self.loot.notice(name, *args, **kwargs)

        self.actor.entity_call = notify
        with self.assertRaisesRegex(OSError, "synthetic display failure"):
            self.q.hit("two")
        self.assertTrue(self.actor.rewards.moved)
        self.actor.entity_call = self.loot.notice
        self.actor.rewards.tell()
        calls = [args[0] for args in self.loot.notices]
        self.assertIn("Backpack.BagItemChanged", calls)

    def test_direct_give_rolls_back_on_save_failure(self):
        # Direct Rewards.give must roll back avatar, bags, weapons, and notices on OSError. -G
        before_roles = deepcopy(self.store.roles)
        before_bags = deepcopy(self.actor.rewards.bags)
        before_weapons = deepcopy(self.actor.weapons)
        self.store.interrupt = True
        with self.assertRaises(OSError):
            self.actor.rewards.give("drop")
        self.assertEqual(self.store.roles, before_roles)
        self.assertEqual(self.actor.rewards.bags, before_bags)
        self.assertEqual(self.actor.weapons, before_weapons)
        self.assertEqual(self.loot.notices, [])
        self.store.interrupt = False
        self.actor.rewards.give("drop")
        self.assertEqual(self.store.writes, 1)

    def test_cross_space_teleport_completes_and_grants_reward(self):
        # Cross-space TaskTeleport to TaskFinishNode must finish atomically with its reward. -G
        node = self.q.graph["NodeData"]["two"]
        node["Type"] = "TaskTeleport"
        node["Param"].update(guideTargetSpaceNo=9, position=[1, 2, 3])
        self.actor.enter_space = lambda *args: self.loot.notice("enter_space", *args)
        self.q.q.travel(self.q.task, node)
        self.assertEqual(self.store.writes, 1)
        self.assert_paid_once()
        calls = [args[0] for args in self.loot.notices]
        self.assertIn("Item.OnReceiveItems", calls)
        self.assertIn("enter_space", calls)

    def test_non_numeric_quest_keys_do_not_crash_session(self):
        # Malformed non-numeric quest or questsDone keys must be skipped safely. -G
        self.actor.avatar["quests"]["bad_key"] = {"node": "two", "done": []}
        self.actor.avatar["questsDone"]["legacy_text"] = 1
        props = self.q.q.props()
        self.assertNotIn("legacy_text", props["Task_finishedTaskRecord"])
        self.assertFalse(self.q.q.can_guide("bad_key"))
        self.q.q.arrive()
        self.q.q.choices(b"npc")
        self.q.q.event("ChangeEquip")
        self.q.q.doubles()

    def test_missing_mod_and_none_gear_artifact_return_safely(self):
        # Missing WeaponModuleData returns None cleanly; new_artifact handles gear=None and small attr pools. -G
        self.assertIsNone(self.loot.module.new_mod(999999))
        self.assertIsNone(self.loot.module.new_artifact(999999, None))
        tables = {
            "ArtifactModuleLaunchData": {"1": {"id": 101, "itemID": 20, "attrPoolID": "p1", "quality": 4}},
            "ArtifactAttrPoolLaunchData": {"p1": {"a": {"attributeID": 1, "weight": 1}}},
            "ArtifactAttrIntervalRandomData": {"1": {"level": 1, "mid": 5, "std": 1, "low": 1, "high": 10}},
        }
        orig_table = self.loot.module.gate.game_table
        self.loot.module.gate.game_table = lambda k: tables.get(k, orig_table(k))
        self.loot.module._artifacts_by_item.cache_clear()
        self.loot.module.entry.cache_clear()
        try:
            art = self.loot.module.new_artifact(20, None)
            self.assertIsNotNone(art)
            self.assertEqual(art["level"], 1)
            self.assertEqual(set(art["randAttr"]), {1})
        finally:
            self.loot.module.gate.game_table = orig_table
            self.loot.module._artifacts_by_item.cache_clear()
            self.loot.module.entry.cache_clear()


if __name__ == "__main__":
    unittest.main()
