"""Offline checkpoint tests using the real store and a two-step synthetic story."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch


SERVER = Path(__file__).resolve().parents[1]
STEPS = [{"quest": "first"}, {"quest": "second", "back": [[0, 0, 0], 0.0], "floor": -9}]


def player(gate, avatar):
    # Exercise only the state transitions: a real session in the first mission, with no connection, timer or client.
    session = gate.GateSession(SimpleNamespace(transport=None), ("127.0.0.1", 0), bytes(6))
    session.avatar, session.avatar_id = avatar, b"player"
    session.mission = session.dungeon = gate.prologue.M1
    session.spaceno, session.space_id, session.filled = 1, "space", "space"
    session.log, session.entity_call, session.set_props, session.set_attr, session.later = (Mock() for _ in range(5))
    return session


def story(gate, steps):
    """The first mission has these steps, for next_step (MISSIONS) and for checkpoint (STORY)."""
    stack = ExitStack()
    stack.enter_context(patch.object(gate.prologue, "STORY", steps))
    stack.enter_context(patch.dict(gate.prologue.MISSIONS, {gate.prologue.M1: steps}))
    return stack


def films(session):
    """The films that the client was told to play. An empty one only takes the last one from the screen, and upstream
    does that at every end of a film, also at one that it does not take."""
    return [told.args[-1] for told in session.set_attr.call_args_list
            if told.args[1] == ["Movie_curMovie", "movieID"] and told.args[-1]]


class TutorialRecovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Even module-level lookups must see an empty runtime, never a local installation.
        root = Path(cls.enterClassContext(tempfile.TemporaryDirectory(dir=SERVER / "tests")))
        cls.code = root / "server"
        cls.code.mkdir()
        cls.enterClassContext(patch.dict(sys.modules))
        # Every module of the server: upstream adds parts often, and the session is made of all of them.
        for source in SERVER.glob("*.py"):
            shutil.copyfile(source, cls.code / source.name)
            sys.modules.pop(source.stem, None)
        # The fork's character store uses a package. Only stage its source modules.
        if (SERVER / "progress").is_dir():
            package = cls.code / "progress"
            package.mkdir()
            for source in (SERVER / "progress").glob("*.py"):
                shutil.copyfile(source, package / source.name)
            for name in tuple(sys.modules):
                if name == "progress" or name.startswith("progress."):
                    del sys.modules[name]
        cls.enterClassContext(patch.object(sys, "path", [str(cls.code)] + sys.path))
        # Clearing and restoring the process environment can drop empty values on Windows.
        env = {k: v for k, v in os.environ.items() if not k.startswith("DRGATE_")}
        env["DRGATE_DB"] = str(root / "empty.json")
        cls.enterClassContext(patch.object(os, "environ", env))
        import gate
        cls.gate = gate
        cls.real_story = gate.prologue.STORY
        cls.enterClassContext(story(gate, STEPS))

    def setUp(self):
        self.path = self.code.parent / (self._testMethodName + ".json")
        self.db = self.gate.DB = self.gate.GateDb(str(self.path))
        self.db.add_avatar(dict(roleid="42", login_step=10, prologue_step=0, level=8, showedSeasonID=5))
        # The store can copy new entries. Use the same live handle as the session.
        self.avatar = self.db.data["avatars"]["42"]
        self.session = player(self.gate, self.avatar)
        self.session.next_step(0)

    def test_failed_write_cannot_advance_a_later_save(self):
        for target in (1, len(STEPS)):
            with self.subTest(target=target):
                self.avatar.update(login_step=10)
                self.avatar.pop("prologue_step", None)
                self.db.save()
                self.session = player(self.gate, self.avatar)
                self.session.next_step(0)
                original = self.path.read_bytes()
                self.session.node, self.session.frozen = 7, True
                with patch.object(os, "replace", side_effect=OSError("write interrupted")):
                    with self.assertRaisesRegex(OSError, "write interrupted"):
                        self.session.next_step(target)
                self.assertEqual(self.path.read_bytes(), original)
                self.assertIs(self.db.data["avatars"]["42"], self.avatar)
                self.db.save()  # unrelated write must not serialize speculative progress
                self.assertEqual(self.path.read_bytes(), original)
                self.assertEqual((self.session.step, self.session.quest), (0, "first"))
                self.assertEqual((self.session.node, self.session.frozen), (7, True))
                self.session.entity_call.assert_not_called()
                self.session.next_step(target)
                saved = json.loads(self.path.read_bytes())["avatars"]["42"]
                self.assertEqual(saved, self.avatar)
                self.assertEqual(saved["login_step"], 10 if target == 1 else 29)
                self.assertEqual(saved.get("prologue_step"), 1 if target == 1 else None)

    def test_restore_refills_without_rewriting_the_checkpoint(self):
        self.session.next_step(1)
        original = self.path.read_bytes()
        restored = player(self.gate, self.avatar)
        restored.ammo = {"slot": ["id", "item", 1, 0]}
        restored.show_ammo = Mock()
        with patch.object(self.gate.prologue, "magazine", return_value=(1, 8)), \
                patch.object(self.db, "save", wraps=self.db.save) as save:
            restored.resume(1)
            restored.later.call_args.args[2]()
            save.assert_not_called()
        self.assertEqual(restored.ammo["slot"][3], 8)
        restored.show_ammo.assert_called_once_with("slot")
        self.assertEqual((restored.quest, restored.floor), ("second", -9))
        self.assertEqual(self.path.read_bytes(), original)

    def test_delayed_resume_cannot_replace_a_changed_checkpoint(self):
        self.session.next_step(1)
        restored = player(self.gate, self.avatar)
        del restored.later  # exercise the real scheduling guard, without waiting
        loop = Mock()
        with patch.object(self.gate.prologue.asyncio, "get_running_loop", return_value=loop):
            restored.resume(1)
        callback = loop.call_later.call_args.args[1]
        self.avatar["prologue_step"] = 0
        self.db.save()
        with patch.object(self.db, "save") as save:
            callback()
            save.assert_not_called()
        self.assertEqual(self.avatar["prologue_step"], 0)
        self.assertEqual(restored.quest, "first")

    def test_same_step_timer_is_bound_to_its_role_and_checkpoint(self):
        self.db.add_avatar(dict(roleid="43", login_step=10))
        original, other = (self.db.data["avatars"][key] for key in ("42", "43"))
        for change in ("role", "checkpoint", "none"):
            with self.subTest(change=change):
                original["prologue_step"] = 0
                session = player(self.gate, original)
                session.next_step(0)
                loop = Mock()
                with patch.object(self.gate.prologue.asyncio, "get_running_loop", return_value=loop):
                    self.gate.prologue.Prologue.later(session, 1, 0, session.next_step)
                if change == "role":
                    session.avatar = other
                elif change == "checkpoint":
                    original.pop("prologue_step")
                with patch.object(self.db, "save") as save:
                    loop.call_later.call_args.args[1]()
                    self.assertEqual(save.call_count, int(change == "none"))
                self.assertNotIn("prologue_step", other)
                self.assertEqual(session.step, int(change == "none"))

    def assert_creator_offer(self, db, key):
        # A blank name is expected on a pending choice, never proof of completion.
        listed = db.avatars()
        self.assertEqual(list(listed), [key])
        role = listed[key]
        self.assertEqual((role["roleid"], role["login_step"], role["name"]), (key, 29, ""))
        self.assertFalse(role.get("noName"))
        self.assertNotIn("prologue_step", role)
        for field in ("bodyType", "voice", "pronoun"):
            self.assertIs(type(role["pub_info"].get(field)), int)

    def ready(self, there=True):
        """The tables of the first mission are there. Without them a new player goes to the role screen at once (upstream has
        no option for it any more)."""
        return patch.object(self.gate, "game_table",
                            side_effect=lambda name: {"1": {}} if there and name in self.gate.PROLOGUE_TABLES else {})

    def test_fresh_creator_offer_survives_relisting(self):
        db = self.gate.GateDb(str(self.path.with_suffix(".fresh.json")))
        with self.ready(False):
            db.offer_character()
        key, = db.data["avatars"]
        self.assert_creator_offer(db, key)
        # Leaving before confirmation must not start over, even if the tables are there by then.
        with self.ready(), patch.object(db, "save") as save:
            db.offer_character()
            self.assert_creator_offer(db, key)
            save.assert_not_called()

    def test_optional_prologue_precedes_the_same_creator_offer(self):
        db = self.gate.GateDb(str(self.path.with_suffix(".fresh.json")))
        with patch.object(self.gate, "DB", db):
            with self.ready():
                db.offer_character()
                key, = db.data["avatars"]
                db.offer_character()
            self.assertEqual(list(db.avatars()), [key])
            role = db.avatars()[key]
            self.assertEqual(role["login_step"], 10)
            self.assertNotIn("prologue_step", role)
            session = player(self.gate, role)
            for _ in STEPS:
                session.next_step()
            self.assertEqual(role["login_step"], 10)
            session.next_step()
            db.offer_character()
            self.assert_creator_offer(db, key)

    def test_returning_profiles_are_not_fresh_even_without_a_name(self):
        for name in ("Example", ""):
            with self.subTest(name=name):
                db = self.gate.GateDb(str(self.path.with_suffix(f".returning-{bool(name)}.json")))
                db.add_avatar(dict(roleid="42", name=name, noName=not name, login_step=30))
                with patch.object(db, "save") as save:
                    for enabled in (False, True):
                        with self.ready(enabled):
                            db.offer_character()
                            listed = db.avatars()
                            self.assertEqual(list(listed), ["42"])
                            role = listed["42"]
                            self.assertEqual((role["login_step"], role["name"]), (30, name))
                    save.assert_not_called()

    def test_quest_save_after_interrupted_finish_keeps_the_checkpoint(self):
        quests = self.session.quests = self.gate.quests.Quests(self.session)
        active = quests.active()
        active["41"] = {"node": 3, "done": []}
        self.avatar["questsDone"] = {"40": 1}
        self.session.next_step(1)
        with patch.object(os, "replace", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                self.session.next_step()
        script = {"StartNodeID": 3, "TaskData": {}, "NodeData": {3: {"Type": "TaskTargetPos", "Param": {}, "Output": {}}}}
        with patch.object(self.gate.quests, "script", return_value=script):
            self.session.cs_Task__SetTopTask(1, 41)
        saved = json.loads(self.path.read_bytes())["avatars"]["42"]
        self.assertEqual((saved["login_step"], saved.get("prologue_step")), (10, 1))
        self.assertEqual((saved["topTask"], saved["quests"]), (41, {"41": {"node": 3, "done": []}}))
        # A transactional store may refresh nested objects. Check the live record
        # and prove that a new edit survives the retry, even after a refresh.
        self.assertEqual(quests.active(), active)
        self.assertIs(quests.active(), self.db.data["avatars"]["42"]["quests"])
        quests.active()["41"]["node"] = 4
        self.session.next_step()
        self.assertEqual(quests.props()["Task_finishedTaskRecord"], {40: {"taskID": 40}})
        self.assertEqual(json.loads(self.path.read_bytes())["avatars"]["42"]["quests"], {"41": {"node": 4, "done": []}})

    def test_completed_or_replaced_role_ignores_late_callbacks(self):
        for step in (20, 29, 30, 10):
            with self.subTest(step=step):
                self.avatar.update(login_step=step, prologue_step=0)
                # Reopening the same role gives it a new owner without registering it twice.
                db = self.gate.GateDb(str(self.path)) if step == 10 else self.db
                self.session = player(self.gate, self.avatar)
                previous = dict(self.avatar)
                with patch.object(self.gate, "DB", db), patch.object(db, "save") as save:
                    self.session.next_step(1)
                    self.session.finish()
                save.assert_not_called()
                self.assertEqual(self.avatar, previous)
                self.session.entity_call.assert_not_called()

    def test_finish_emits_once_and_keeps_the_season_writer_attached(self):
        with patch.object(self.db, "save", wraps=self.db.save) as save:
            self.session.next_step(1)
            self.session.next_step()
            self.session.finish()
            self.assertEqual(save.call_count, 2)
        self.session.entity_call.assert_called_once()
        self.assertIs(self.db.data["avatars"]["42"], self.avatar)
        self.session.cs_Season__SetShowedSeason(1)
        saved = json.loads(self.path.read_bytes())["avatars"]["42"]
        self.assertEqual(saved, dict(roleid="42", login_step=29, level=8, showedSeasonID=self.gate.SEASON))

    def test_trigger_reload_returns_to_last_checkpoint_not_an_unfinished_step(self):
        steps = [{"go": "start", "at": [0, 0, 0]}, dict(STEPS[1], go="saved", at=[1, 0, 0]),
                 {"go": "incomplete", "at": [2, 0, 0]}]
        path = self.path.with_suffix(".fresh.json")
        db = self.gate.GateDb(str(path))
        with patch.object(self.gate, "DB", db), story(self.gate, steps):
            with self.ready():
                db.offer_character()
            (key, role), = db.avatars().items()
            self.assertEqual(role["login_step"], 10)
            self.assertNotIn("prologue_step", role)
            active = player(self.gate, role)
            active.next_step()
            first = active.node
            active.cs_Task__TryFinishEtsTaskNode(1, first)
            checkpoint = active.node
            active.cs_Task__TryFinishEtsTaskNode(1, first)
            self.assertEqual((active.step, active.node), (1, checkpoint))
            active.cs_Task__TryFinishEtsTaskNode(1, checkpoint)
            self.assertEqual((active.step, role["prologue_step"]), (2, 1))
            on_disk = path.read_bytes()
            db = self.gate.DB = self.gate.GateDb(str(path))
            db.offer_character()
            self.assertEqual(list(db.avatars()), [key])
            restored = player(self.gate, db.avatars()[key])
            restored.cs_Space__OnTeleportDoneSec(1)
            restored.cs_Space__OnTeleportDoneSec(1)
            restored.later.assert_called_once()
            restored.later.call_args.args[2]()
            self.assertEqual((restored.step, restored.node), (1, checkpoint))
            self.assertEqual(path.read_bytes(), on_disk)

    def test_trigger_reloads_a_checkpoint_shifted_by_a_story_update(self):
        steps = [STEPS[0], STEPS[1], {"quest": "between"}, {"quest": "later", "back": [[2, 0, 0], 0.0]}]
        with story(self.gate, steps):
            for saved, expected in ((2, 1), (9, 3)):
                with self.subTest(saved=saved):
                    self.avatar["prologue_step"] = saved
                    self.db.save()
                    restored = player(self.gate, self.avatar)
                    restored.cs_Space__OnTeleportDoneSec(1)
                    restored.later.assert_called_once()
                    with patch.object(self.db, "save", wraps=self.db.save) as save:
                        restored.later.call_args.args[2]()
                        save.assert_called_once()
                    self.assertEqual(restored.step, expected)
                    self.assertEqual(json.loads(self.path.read_bytes())["avatars"]["42"]["prologue_step"], expected)

    def test_trigger_preserves_cleanup_until_the_checkpoint_commits(self):
        session = self.session
        session.remove_entity = Mock()
        session.helpers, session.to_come = ["active"], ["waiting"]
        with patch.object(os, "replace", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                session.next_step(1)
        session.remove_entity.assert_not_called()
        self.assertEqual((session.helpers, session.to_come), (["active"], ["waiting"]))
        session.next_step(1)
        session.remove_entity.assert_called_once_with("active")
        self.assertEqual((session.helpers, session.to_come), ([], []))
        session.helpers, session.to_come = ["last"], ["waiting"]
        session.next_step()
        self.assertEqual(session.remove_entity.call_count, 2)
        session.remove_entity.assert_called_with("last")
        self.assertEqual((session.helpers, session.to_come), ([], []))

    def test_shifted_checkpoint_keeps_reinforcements_until_finish_is_saved(self):
        wave = dict(STEPS[1], fight=True, enemies=["first"], help=["waiting"])
        self.avatar["prologue_step"] = 2
        self.db.save()
        restored = player(self.gate, self.avatar)
        restored.enter = Mock(return_value=["active"])
        restored.show_fight, restored.remove_entity = Mock(), Mock()
        restored.enemies.find = Mock(return_value=SimpleNamespace(prefab_id="first"))  # no boss: there is no table that says so
        with story(self.gate, [STEPS[0], wave]):
            restored.cs_Space__OnTeleportDoneSec(1)
            restored.later.call_args.args[2]()
            restored.enter.assert_called_once_with(["first"])
            restored.show_fight.assert_called_once_with(True)
            self.assertEqual((restored.step, restored.fight, restored.to_come), (1, ["active"], ["waiting"]))
            self.assertIsNot(restored.to_come, wave["help"])
            restored.helpers = ["left", "right"]
            before = self.path.read_bytes()
            self.assertEqual(json.loads(before)["avatars"]["42"]["prologue_step"], 1)
            replace = os.replace

            def interrupt(source, target):
                if Path(target) == self.path:
                    raise OSError("primary interrupted")
                return replace(source, target)

            with patch.object(os, "replace", side_effect=interrupt):
                with self.assertRaisesRegex(OSError, "primary interrupted"):
                    restored.next_step()
            self.assertEqual(self.path.read_bytes(), before)
            self.assertEqual((restored.step, restored.helpers, restored.to_come), (1, ["left", "right"], ["waiting"]))
            restored.remove_entity.assert_not_called()
            restored.entity_call.assert_not_called()
            restored.next_step()
            restored.finish()
            self.assertEqual(restored.remove_entity.call_args_list, [call("left"), call("right")])
            self.assertEqual((restored.helpers, restored.to_come), ([], []))
            restored.entity_call.assert_called_once()
            saved = self.gate.GateDb(str(self.path)).data["avatars"]["42"]
            self.assertEqual(saved["login_step"], 29)
            self.assertNotIn("prologue_step", saved)

    def test_duplicate_movie_trigger_leaves_the_next_step_active(self):
        session = self.session
        session.set_attr = Mock()
        with story(self.gate, [{"movie": "first"}, {"movie": "second"}]):
            session.next_step(0)
            session.cs_Movie__PlayMontageOver(1, "first")
            self.assertEqual(session.step, 1)
            self.assertEqual(session.set_attr.call_args.args[-1], "second")
            session.set_attr.reset_mock()
            session.cs_Movie__PlayMontageOver(1, "first")
            self.assertEqual(films(session), [])
            self.assertEqual(session.step, 1)
            session.cs_Movie__PlayMontageOver(1, "second")
            session.cs_Movie__PlayMontageOver(1, "second")
            self.assertEqual(films(session), [])
            session.entity_call.assert_called_once()
            self.assertEqual(self.avatar["login_step"], 29)

    def test_incomplete_objective_ignores_an_empty_movie_trigger(self):
        session = self.session
        session.set_attr = Mock()
        with story(self.gate, [{"go": "target", "at": [1, 0, 0]}, STEPS[1]]):
            session.next_step(0)
            node = session.node
            before, told = self.path.read_bytes(), session.entity_call.call_count
            session.cs_Task__TryFinishEtsTaskNode(1, "different")
            session.cs_Movie__PlayMontageOver(1, None)
            self.assertEqual((session.step, session.node), (0, node))
            self.assertEqual(self.path.read_bytes(), before)
            self.assertEqual(films(session), [])
            self.assertEqual(session.entity_call.call_count, told)
            session.cs_Task__TryFinishEtsTaskNode(1, node)
            session.cs_Task__TryFinishEtsTaskNode(1, node)
            self.assertEqual((session.step, self.avatar["prologue_step"]), (1, 1))

    def test_trigger_from_another_character_cannot_save_progress(self):
        with story(self.gate, [{"go": "target", "at": [1, 0, 0]}, STEPS[1]]):
            self.session.next_step(0)
            self.db.add_avatar(dict(roleid="43", login_step=10))
            other = self.db.data["avatars"]["43"]
            before = self.path.read_bytes()
            self.session.avatar = other
            self.session.cs_Task__TryFinishEtsTaskNode(1, self.session.node)
            self.assertEqual(self.session.step, 0)
            self.assertNotIn("prologue_step", other)
            self.assertEqual(self.path.read_bytes(), before)

    def test_checkpoint_cannot_complete_before_its_delayed_restore(self):
        for kind in ("go", "movie"):
            with self.subTest(kind=kind):
                target = {"go": "target", "at": [1, 0, 0]} if kind == "go" else {"movie": "second"}
                steps = [STEPS[0], dict(STEPS[1], **target)]
                with story(self.gate, steps):
                    self.avatar.update(login_step=10, prologue_step=1)
                    self.db.save()
                    before = self.path.read_bytes()
                    restored = player(self.gate, self.avatar)
                    restored.set_attr = Mock()
                    restored.resume(1)
                    begin = restored.later.call_args.args[2]
                    if kind == "go":
                        restored.cs_Task__TryFinishEtsTaskNode(1, None)
                    else:
                        restored.cs_Movie__PlayMontageOver(1, "second")
                    self.assertEqual(self.path.read_bytes(), before)
                    restored.entity_call.assert_not_called()
                    self.assertEqual(films(restored), [])
                    begin()
                    if kind == "go":
                        self.assertIsNotNone(restored.node)
                        restored.cs_Task__TryFinishEtsTaskNode(1, restored.node)
                        restored.cs_Task__TryFinishEtsTaskNode(1, None)
                    else:
                        restored.cs_Movie__PlayMontageOver(1, "second")
                    self.assertEqual(self.avatar["login_step"], 29)
                    self.assertNotIn("prologue_step", self.avatar)

    def test_interrupted_checkpoint_keeps_its_trigger_retryable(self):
        session = self.session
        session.set_attr = Mock()
        with story(self.gate, [{"movie": "first"}, STEPS[1]]):
            session.next_step(0)
            session.set_attr.reset_mock()
            before = self.path.read_bytes()
            with patch.object(os, "replace", side_effect=OSError("interrupted")):
                with self.assertRaises(OSError):
                    session.cs_Movie__PlayMontageOver(1, "first")
            self.assertEqual(self.path.read_bytes(), before)
            self.assertEqual(session.step, 0)
            self.assertEqual(films(session), [])
            session.cs_Movie__PlayMontageOver(1, "first")
            self.assertEqual((session.step, films(session)), (1, []))
            self.assertEqual(json.loads(self.path.read_bytes())["avatars"]["42"]["prologue_step"], 1)

    def test_position_update_waits_for_delayed_restore_and_active_owner(self):
        def pos_frame(eid, pos):
            xyz = b"".join(struct.pack("<Bf", i << 3 | 5, v) for i, v in enumerate(pos, 1))
            return {1: [eid], 2: [self.gate.pb_field(4, xyz)]}

        # Real STORY[17] ("Leave the library.") spawns 3.90m from its "go" target (range 4).
        # A position update during resume's weapon-draw wait must not skip the checkpoint restore.
        with story(self.gate, self.real_story):
            self.avatar.update(login_step=10, prologue_step=18)
            self.db.save()
            restored = player(self.gate, self.avatar)
            del restored.later
            restored.arrived = True
            restored.zev, restored.give_weapon = Mock(), Mock()  # the Ghost needs the tables of the game
            restored.ammo = {"kinetic": ["uid", "aw01c01", 1, 0]}
            restored.show_ammo = Mock()
            loop = Mock()
            with patch.object(self.gate.prologue.asyncio, "get_running_loop", return_value=loop):
                restored.cs_Space__OnTeleportDoneSec(1)
            begin = loop.call_later.call_args.args[1]
            before = self.path.read_bytes()
            restored.on_game_update_pos_info(pos_frame(b"player", self.real_story[17]["back"][0]))
            self.assertEqual(restored.step, 17)
            self.assertEqual(self.path.read_bytes(), before)
            restored.show_ammo.assert_not_called()
            with patch.object(self.gate.prologue, "magazine", return_value=(37, 370)):
                begin()
            self.assertEqual(restored.step, 17)
            self.assertEqual(json.loads(self.path.read_bytes())["avatars"]["42"]["prologue_step"], 17)
            self.assertEqual(restored.ammo["kinetic"][3], 370)
            with patch.object(self.gate.prologue.asyncio, "get_running_loop", return_value=loop):  # the next step sets timers
                restored.on_game_update_pos_info(pos_frame(b"player", self.real_story[17]["back"][0]))
            self.assertEqual(restored.step, 18)

        # A switched active role in LOGIN_STEP_M1 must not advance another role's "go" step.
        with story(self.gate, [{"go": "target", "at": [1.0, 0.0, 0.0]}, STEPS[1]]):
            self.avatar.update(login_step=10, prologue_step=0)
            self.db.add_avatar(dict(roleid="43", login_step=10))
            other = self.db.data["avatars"]["43"]
            session = player(self.gate, self.avatar)
            session.arrived = True
            session.next_step(0)
            before = self.path.read_bytes()
            session.avatar = other
            session.on_game_update_pos_info(pos_frame(b"player", [1.0, 0.0, 0.0]))
            self.assertEqual(session.step, 0)
            self.assertNotIn("prologue_step", other)
            self.assertEqual(self.path.read_bytes(), before)

    def test_normalized_remaps_and_stale_same_destination_timers(self):
        course = [{"quest": f"step-{i}"} for i in range(6)]
        for i in (1, 4):
            course[i]["back"] = [[i, 0, 0], 0.0]
        with story(self.gate, course):
            for raw, target in ((2, 1), (3, 1), (5, 4), (9, 4), (1, 1), (4, 4)):
                with self.subTest(remap=(raw, target)):
                    self.avatar.update(login_step=10, prologue_step=raw)
                    self.db.save()
                    restored = player(self.gate, self.avatar)
                    del restored.later
                    loop = Mock()
                    with patch.object(self.gate.prologue.asyncio, "get_running_loop", return_value=loop):
                        restored.cs_Space__OnTeleportDoneSec(1)
                    callback = loop.call_later.call_args.args[1]
                    with patch.object(self.db, "save", wraps=self.db.save) as save:
                        callback()
                        self.assertEqual(save.call_count, int(raw != target))
                    self.assertEqual(restored.step, target)
                    self.assertEqual(json.loads(self.path.read_bytes())["avatars"]["42"]["prologue_step"], target)

            for raw, newer in ((3, 2), (2, 3), (5, 9), (9, 5), (3, 1), (9, 4)):
                with self.subTest(stale=(raw, newer)):
                    self.avatar.update(login_step=10, prologue_step=raw, showedSeasonID=0)
                    self.db.save()
                    restored = player(self.gate, self.avatar)
                    restored.remove_entity = Mock()
                    del restored.later
                    loop = Mock()
                    with patch.object(self.gate.prologue.asyncio, "get_running_loop", return_value=loop):
                        restored.cs_Space__OnTeleportDoneSec(1)
                    callback = loop.call_later.call_args.args[1]
                    peer = self.gate.GateDb(str(self.path))
                    peer.data["avatars"]["42"]["prologue_step"] = newer
                    peer.save()
                    restored.cs_Season__SetShowedSeason(1)
                    saved = self.path.read_bytes()
                    restored.helpers, restored.to_come = ["held"], ["waiting"]
                    with patch.object(self.db, "save", wraps=self.db.save) as save:
                        callback()
                        save.assert_not_called()
                    self.assertEqual(self.path.read_bytes(), saved)
                    restored.remove_entity.assert_not_called()
                    self.assertEqual((restored.helpers, restored.to_come), (["held"], ["waiting"]))

    def test_resume_weapon_draws_respect_stale_checkpoint_and_role_switch(self):
        with story(self.gate, self.real_story):
            for mode in ("season_change", "role_switch", "finished", "active"):
                with self.subTest(mode=mode):
                    self.avatar.update(login_step=10, prologue_step=23, showedSeasonID=0)
                    self.db.save()
                    if "43" not in self.db.data["avatars"]:
                        self.db.add_avatar(dict(roleid="43", login_step=10, showedSeasonID=0))
                    other = self.db.data["avatars"]["43"]
                    restored = player(self.gate, self.avatar)
                    del restored.later
                    restored.set_attr, restored.move_zev = Mock(), Mock()
                    scheduled = []
                    loop = Mock()
                    loop.call_later.side_effect = lambda delay, fn, *args: scheduled.append((delay, fn, args))
                    with patch.object(self.gate.prologue.asyncio, "get_running_loop", return_value=loop):
                        restored.cs_Space__OnTeleportDoneSec(1)
                    self.assertEqual([d for d, _, _ in scheduled], [0, 4, 8])
                    if mode == "season_change":
                        peer = self.gate.GateDb(str(self.path))
                        peer.data["avatars"]["42"]["prologue_step"] = 22
                        peer.save()
                        restored.cs_Season__SetShowedSeason(1)
                    elif mode == "role_switch":
                        restored.avatar = other
                    elif mode == "finished":
                        self.avatar["login_step"] = self.gate.LOGIN_STEP_M2DONE
                    for _, fn, args in scheduled[:2]:  # delayed rifle + launcher draws
                        fn(*args)
                    if mode == "active":
                        self.assertEqual(restored.slot, "energy")
                        self.assertEqual(set(restored.ammo), {"kinetic", "energy"})
                        self.assertEqual(restored.entity_call.call_count, 2)
                    else:
                        self.assertEqual(restored.slot, "")
                        self.assertEqual(restored.ammo, {})
                        restored.set_attr.assert_not_called()
                        restored.entity_call.assert_not_called()

    def test_checkpoint_and_next_step_reject_negative_or_malformed_indices(self):
        with story(self.gate, self.real_story):
            for bad in (-2, -1, True, False, "5", 3.5, None):
                with self.subTest(bad=bad):
                    self.assertEqual(self.gate.prologue.checkpoint(bad), 0)
            self.assertEqual(self.gate.prologue.checkpoint(0), 0)
            self.assertEqual(self.gate.prologue.checkpoint(3), 3)
            self.assertEqual(self.gate.prologue.checkpoint(18), 17)
            self.assertEqual(self.gate.prologue.checkpoint(999), 35)
            session = player(self.gate, self.avatar)
            session.set_attr = Mock()
            for bad_step in (-1, -5, True):
                session.next_step(bad_step)
            self.assertEqual(session.step, -1)
            session.set_attr.assert_not_called()
            session.entity_call.assert_not_called()

    def test_concurrent_conflict_rolls_back_and_retries_after_refresh(self):
        self.avatar.update(login_step=10, prologue_step=0, showedSeasonID=1)
        self.db.save()
        session = player(self.gate, self.avatar)
        session.next_step(0)
        session.helpers, session.to_come = ["held"], ["waiting"]
        session.remove_entity = Mock()
        peer = self.gate.GateDb(str(self.path))
        peer.data["avatars"]["42"]["showedSeasonID"] = 99
        peer.save()
        with self.assertRaises(self.gate.Conflict):
            session.next_step(1)
        self.assertIs(self.db.data["avatars"]["42"], self.avatar)
        self.assertEqual((session.step, self.avatar["prologue_step"]), (0, 0))
        self.assertEqual((session.helpers, session.to_come), (["held"], ["waiting"]))
        session.remove_entity.assert_not_called()
        self.assertTrue(self.db.profile.refresh())
        self.assertEqual(self.avatar["showedSeasonID"], 99)
        session.next_step(1)
        saved = json.loads(self.path.read_bytes())["avatars"]["42"]
        self.assertEqual((saved["prologue_step"], saved["showedSeasonID"]), (1, 99))
        session.remove_entity.assert_called_once_with("held")

    def test_restart_from_checkpoint_and_again_at_role_choice(self):
        # First process reaches a checkpoint. Each restart imports a fresh store.
        self.session.next_step(1)
        for phase in ("resume", "pending"):
            subprocess.run([sys.executable, "-I", "-B", str(Path(__file__).resolve()), phase],
                           cwd=self.code, check=True, env=dict(os.environ, DRGATE_DB=str(self.path)),
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


if __name__ == "__main__" and len(sys.argv) == 2 and sys.argv[1] in ("resume", "pending"):
    if not os.environ.get("DRGATE_DB") or Path(os.environ["DRGATE_DB"]).parent != Path.cwd().parent:
        raise SystemExit("restart requires the isolated test folder")
    sys.path.insert(0, os.getcwd())
    import gate
    story(gate, STEPS).__enter__()
    saved = gate.DB.data["avatars"]["42"]
    if sys.argv[1] == "resume":
        assert (saved["login_step"], saved["prologue_step"]) == (10, 1)
        session = player(gate, saved)
        session.cs_Space__OnTeleportDoneSec(1)
        session.later.call_args.args[2]()  # run the selected continuation without a timer
        assert (session.step, session.quest) == (1, "second")
        session.next_step()
        session.cs_Season__SetShowedSeason(1)
    else:
        assert saved == dict(roleid="42", login_step=29, level=8, showedSeasonID=gate.SEASON)
elif __name__ == "__main__":
    unittest.main()
