"""Offline subtitle regressions. No game, window, real input or profile. -A"""
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from haven_dialogue import ATTACHING, Panel, SIZE, TEXT, WORD


class SubtitleTest(unittest.TestCase):
    def start(self, retained=None):
        self.rows = [("A", "First"), ("B", "Second")]
        marker = SimpleNamespace(name="Example", xyz=(0, 0, 0), radius=1)
        trial = SimpleNamespace(steps="ABCC", points=[marker]*4,
                                conversations=[(), (), self.rows, self.rows])
        self.actor = SimpleNamespace(role="a", position=marker.xyz, interact=Mock(return_value=True),
                                     progress=Mock(return_value={"step": 2, "line": 1}))
        self.page = bytearray(SIZE) if retained is None else retained
        self.panel = Panel(trial, self.page)
        self.panel.select(self.actor)
        self.panel.tick()
        self.assertIn("First", self.panel.last)

    def request(self, version):
        WORD.pack_into(self.page, 4, version)
        self.panel.tick()
        self.assertEqual(WORD.unpack_from(self.page, 4)[0], 0)

    def test_invalid_then_recovered(self):
        for bad in (None, (), ("A", None), ("A", ""), ("A", "x\0y"),
                    ("A", "\ud800"), ("A", "\U0001f604"*2050)):
            with self.subTest(kind=type(bad).__name__):
                self.start()
                old = self.panel.version
                self.rows[0] = bad
                self.request(old)
                self.assertFalse(any(self.page[TEXT:]))
                self.rows[0] = ("A", "First")
                self.request(old)
                self.assertIn("First", self.panel.last)
                self.actor.interact.assert_not_called()
                self.request(self.panel.version)
                self.actor.interact.assert_called_once_with(2, read_line=True)

    def test_missing_next_never_commits(self):
        self.start()
        self.rows[1] = ("B", " ")
        self.request(self.panel.version)
        self.actor.interact.assert_not_called()

    def test_exited_publisher_cannot_confirm_a_reopened_caption(self):
        # Keep the old page and a pending confirmation across a process exit.
        previous = subprocess.run(
            [sys.executable, "-I", "-B", __file__, "--fixture-page"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, check=True, timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(len(previous.stdout), SIZE)
        old = WORD.unpack_from(previous.stdout)[0]
        self.assertEqual(WORD.unpack_from(previous.stdout, 4)[0], old)
        self.start(bytearray(previous.stdout))
        self.assertNotEqual(old, self.panel.version)
        self.request(old)
        self.actor.interact.assert_not_called()
        self.request(self.panel.version)
        self.actor.interact.assert_called_once_with(2, read_line=True)

    def test_replaced_caption_and_stale_cursor(self):
        self.start()
        self.page[TEXT:] = bytes(SIZE-TEXT)
        self.request(self.panel.version)
        self.actor.interact.assert_not_called()
        self.actor.progress.return_value["line"] = 3
        self.request(self.panel.version)
        self.assertFalse(any(self.page[TEXT:]))
        self.actor.interact.assert_not_called()

    def test_reopen_during_read(self):
        self.start()

        def reading():
            WORD.pack_into(self.page, ATTACHING, 1)
            return {"step": 2, "line": 1}

        self.actor.progress.side_effect = reading
        self.request(self.panel.version)
        self.assertFalse(any(self.page[TEXT:]))
        self.actor.interact.assert_not_called()

    def test_reopen_during_idle_read_clears_the_previous_character(self):
        self.start()

        def reading():
            WORD.pack_into(self.page, ATTACHING, 1)
            return {"step": 2, "line": 1}

        self.actor.progress.side_effect = reading
        self.panel.tick()
        self.assertIsNone(self.panel.session)
        self.assertFalse(any(self.page[TEXT:]))
        self.assertEqual(WORD.unpack_from(self.page, ATTACHING)[0], 0)
        self.actor.interact.assert_not_called()

    def test_republish_damaged_page_without_input(self):
        self.start()
        old = self.panel.version
        self.page[TEXT] = 0
        self.panel.tick()
        self.assertNotEqual(old, self.panel.version)
        self.assertIn("First", self.page[TEXT:].decode("utf-16-le"))
        self.request(old)
        self.actor.interact.assert_not_called()

    def test_identical_caption_on_next_objective_needs_a_new_confirmation(self):
        for idle_first in (False, True):
            with self.subTest(idle_first=idle_first):
                self.start()
                old, text = self.panel.version, self.panel.last
                self.actor.progress.return_value["step"] = 3
                if idle_first:
                    self.panel.tick()
                self.request(old)
                self.actor.interact.assert_not_called()
                self.assertEqual(text, self.panel.last)
                self.assertNotEqual(old, self.panel.version)
                self.request(self.panel.version)
                self.actor.interact.assert_called_once_with(3, read_line=True)

    def test_selection_during_read_does_not_restore_old_caption(self):
        self.start()
        other = SimpleNamespace(position=None, interact=Mock())

        def switch():
            self.panel.select(other)
            return {"step": 2, "line": 1}

        self.actor.progress.side_effect = switch
        self.request(self.panel.version)
        self.assertIs(self.panel.session, other)
        self.assertFalse(any(self.page[TEXT:]))
        self.actor.interact.assert_not_called()
        other.interact.assert_not_called()

    def test_new_character_on_same_provider_needs_a_new_confirmation(self):
        for when in ("before", "idle", "reading"):
            with self.subTest(when=when):
                self.start()
                old = self.panel.version

                def switch():
                    self.actor.role = "b"
                    return {"step": 2, "line": 1}

                if when == "reading":
                    self.actor.progress.side_effect = switch
                else:
                    switch()
                if when == "idle":
                    self.panel.tick()
                self.request(old)
                self.panel.tick()
                self.actor.interact.assert_not_called()
                self.assertIn("First", self.panel.last)
                self.request(self.panel.version)
                self.actor.interact.assert_called_once_with(2, read_line=True)

    def test_rejected_read_and_deselection_clear_the_page(self):
        self.start()
        old = self.panel.version
        self.actor.progress.side_effect = ValueError("invalid checkpoint")
        self.request(old)
        self.assertFalse(any(self.page[TEXT:]))
        self.actor.role = None
        self.actor.progress.side_effect = AssertionError("no character")
        self.request(old)
        self.actor.progress.side_effect = None
        self.actor.role = "b"
        self.request(old)
        self.assertIn("First", self.panel.last)
        self.actor.interact.assert_not_called()
        self.actor.interact.side_effect = ValueError("unexpected write failure")
        with self.assertRaisesRegex(ValueError, "unexpected write failure"):
            self.request(self.panel.version)

    def test_guide_distance_is_evaluated_once_per_view(self):
        self.start()
        with patch("haven_dialogue.math.dist", return_value=0) as distance:
            self.panel.tick()
            self.assertEqual(distance.call_count, 1)


if __name__ == "__main__":
    if sys.argv[1:] == ["--fixture-page"]:
        fixture = SubtitleTest()
        fixture.start()
        WORD.pack_into(fixture.page, 4, fixture.panel.version)
        sys.stdout.buffer.write(fixture.page)
    else:
        unittest.main()
