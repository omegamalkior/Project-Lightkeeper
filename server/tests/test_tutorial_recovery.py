"""Offline checkpoint tests using the real store and a two-step synthetic story."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch


SERVER = Path(__file__).resolve().parents[1]
MODULES = ("gate", "prologue", "mpack", "abilities", "characters", "combat", "enemies", "quests", "rewards")
STEPS = [{"quest": "first"}, {"quest": "second", "back": [0, 0, 0], "floor": 1}]


def player(gate, avatar):
    # Exercise only the state transitions. There is no connection, timer or client.
    session = object.__new__(gate.GateSession)
    session.prologue_init()
    session.avatar, session.avatar_id = avatar, 1
    session.log, session.entity_call, session.set_props, session.later = (Mock() for _ in range(4))
    return session


class TutorialRecovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Even module-level lookups must see an empty runtime, never a local installation.
        root = Path(cls.enterClassContext(tempfile.TemporaryDirectory(dir=SERVER / "tests")))
        cls.code = root / "server"
        cls.code.mkdir()
        cls.enterClassContext(patch.dict(sys.modules))
        for name in MODULES:
            shutil.copyfile(SERVER / (name + ".py"), cls.code / (name + ".py"))
            sys.modules.pop(name, None)
        cls.enterClassContext(patch.object(sys, "path", [str(cls.code)] + sys.path))
        # Clearing and restoring the process environment can drop empty values on Windows.
        env = {k: v for k, v in os.environ.items() if not k.startswith("DRGATE_")}
        env["DRGATE_DB"] = str(root / "empty.json")
        cls.enterClassContext(patch.object(os, "environ", env))
        import gate
        cls.gate = gate
        gate.prologue.STORY = STEPS

    def setUp(self):
        self.path = self.code.parent / (self._testMethodName + ".json")
        self.db = self.gate.DB = self.gate.GateDb(str(self.path))
        self.avatar = dict(roleid="42", login_step=10, prologue_step=0, level=8, showedSeasonID=5)
        self.db.add_avatar(self.avatar)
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
        self.assertEqual((restored.quest, restored.floor), ("second", 1))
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
        for change in ("role", "checkpoint", "none"):
            with self.subTest(change=change):
                original = dict(roleid="42", login_step=10, prologue_step=0)
                other = dict(roleid="43", login_step=10)
                self.db.add_avatar(original)
                self.db.add_avatar(other)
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

    def test_fresh_creator_offer_survives_relisting(self):
        self.assertFalse(self.gate.PROLOGUE)
        db = self.gate.GateDb(str(self.path.with_suffix(".fresh.json")))
        db.offer_character()
        key, = db.data["avatars"]
        self.assert_creator_offer(db, key)
        # Leaving before confirmation must not start over, even if the option changes.
        with patch.object(self.gate, "PROLOGUE", True), patch.object(db, "save") as save:
            db.offer_character()
            self.assert_creator_offer(db, key)
            save.assert_not_called()

    def test_optional_prologue_precedes_the_same_creator_offer(self):
        db = self.gate.GateDb(str(self.path.with_suffix(".fresh.json")))
        with patch.object(self.gate, "DB", db), patch.object(self.gate, "PROLOGUE", True):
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
                        with patch.object(self.gate, "PROLOGUE", enabled):
                            db.offer_character()
                            listed = db.avatars()
                            self.assertEqual(list(listed), ["42"])
                            role = listed["42"]
                            self.assertEqual((role["login_step"], role["name"]), (30, name))
                    save.assert_not_called()

    def test_quest_save_after_interrupted_finish_keeps_the_checkpoint(self):
        quests = self.gate.quests.Quests(self.session)
        active = quests.active()
        active["41"] = {"node": 3}
        self.avatar["questsDone"] = {"40": 1}
        self.session.next_step(1)
        with patch.object(os, "replace", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                self.session.next_step()
        self.session.cs_Task__SetTopTask(1, 41)
        saved = json.loads(self.path.read_bytes())["avatars"]["42"]
        self.assertEqual((saved["login_step"], saved.get("prologue_step")), (10, 1))
        self.assertEqual((saved["topTask"], saved["quests"]), (41, {"41": {"node": 3}}))
        self.assertIs(quests.active(), active)
        self.session.next_step()
        self.assertEqual(quests.props()["Task_finishedTaskRecord"], {40: 1})
        self.assertEqual(json.loads(self.path.read_bytes())["avatars"]["42"]["quests"], active)

    def test_completed_or_replaced_role_ignores_late_callbacks(self):
        for step in (20, 29, 30, 10):
            with self.subTest(step=step):
                self.avatar.update(login_step=step, prologue_step=0)
                # Step 10 is still active, but now owned by a replacement record.
                self.db.add_avatar(dict(self.avatar) if step == 10 else self.avatar)
                self.session = player(self.gate, self.avatar)
                previous = dict(self.avatar)
                with patch.object(self.db, "save") as save:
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
    gate.prologue.STORY = STEPS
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
