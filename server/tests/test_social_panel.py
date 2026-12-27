"""Withdrawn Tk widgets in a noninteractive Windows session. No desktop input."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@unittest.skipUnless(sys.platform == "win32" and os.getenv("LIGHTKEEPER_PANEL_TEST") == "1",
                     "requires isolated Windows desktop with Tk")
class PanelTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from social_panel import Panel
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "qa.sqlite3"
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.panels = []
        for actor in ("101", "202"):
            win = tk.Toplevel(self.root)
            win.withdraw()
            self.panels.append(Panel(win, path, actor))
        self.a, self.b = self.panels

    def click(self, panel, caption):
        stack = [panel.root]
        while stack:
            widget = stack.pop()
            if widget.winfo_class() == "Button" and widget["text"].split(" (")[0] == caption:
                widget.invoke()
                return
            stack.extend(widget.winfo_children())
        self.fail("missing button " + caption)

    def select(self, panel, arg):
        index = next(i for i, row in enumerate(panel.rows) if row[1] == arg)
        panel.listbox.selection_clear(0, "end")
        panel.listbox.selection_set(index)
        panel.select()

    def reopen(self, actor):
        """Fresh local role, same disposable store. No game profile lookup."""
        import tkinter as tk
        from social_panel import Panel
        win = tk.Toplevel(self.root)
        win.withdraw()
        panel = Panel(win, self.a.path, actor)
        self.click(panel, "Clan")
        return panel

    def seed(self):
        from social_state import perform
        a, b = "1010000001", "2020000002"
        clan = perform(self.a.path, a, "create", "Same title")["clan"]
        perform(self.a.path, a, "invite", b)
        perform(self.a.path, b, "join", str(clan["id"]))
        return a, b

    def test_reopen_distinct_roles(self):
        from social_state import perform
        a, b = self.seed()
        for actor, other, can_edit in [(a, b, True), (b, a, False),
                                       (b, a, True), (a, b, False)]:
            panel = self.reopen(actor)
            self.select(panel, other)
            self.assertEqual(bool(panel.actions.winfo_children()), can_edit)
            self.assertIsNone(panel.pending)
            panel.root.destroy()
            if actor == b and not can_edit:
                with self.assertRaises(ValueError):
                    perform(self.a.path, b, "kick", a)
                perform(self.a.path, a, "transfer", b)

    def test_focus_return_refreshes_owner_and_member(self):
        from social_state import perform
        a, b = self.seed()
        owner, member = self.reopen(a), self.reopen(b)
        self.select(owner, b)
        self.click(owner, "Remove")
        self.assertIsNotNone(owner.pending)
        for panel in (owner, member):
            panel.root.event_generate("<FocusOut>")
        perform(self.a.path, a, "transfer", b)
        for panel in (owner, member):
            panel.root.event_generate("<FocusIn>")
        self.root.update_idletasks()
        self.assertIsNone(owner.pending)
        self.select(owner, b)
        self.assertFalse(owner.actions.winfo_children())
        self.select(member, a)
        self.assertTrue(member.actions.winfo_children())

    def test_stale_disband_cannot_affect_replacement_clan(self):
        from social_state import perform
        a, _ = self.seed()
        panel = self.reopen(a)
        self.click(panel, "Disband")
        perform(panel.path, a, "disband")
        replacement = perform(panel.path, a, "create", "Same title")["clan"]
        self.click(panel, "Disband")
        self.assertEqual(perform(panel.path, a, "show")["clan"], replacement)

    def test_refresh_error_clears_privileged_actions(self):
        import sqlite3
        from unittest.mock import patch
        a, b = self.seed()
        panel = self.reopen(a)
        self.select(panel, b)
        self.click(panel, "Remove")
        with patch("social_panel.perform", side_effect=sqlite3.OperationalError("busy")):
            self.click(panel, "Refresh")
        self.assertFalse(panel.rows)
        self.assertIsNone(panel.pending)
        self.assertFalse(panel.body.winfo_children())
        self.click(panel, "Refresh")
        self.assertTrue(panel.rows)

    def test_opening_key_repeat_cannot_close_panel(self):
        # Like the loader, use a fresh Tk interpreter. Windows Tk can drop
        # synthetic keys after an earlier root has been destroyed.
        subprocess.run([sys.executable, "-I", "-B", __file__, "--repeat-probe"],
                       creationflags=subprocess.CREATE_NO_WINDOW, check=True, timeout=30)

    def test_editing_then_restoring_target_cancels_confirmation(self):
        from social_state import perform
        a = self.a
        a.entry.insert(0, "202")
        self.click(a, "Block")
        for value in ("303", "202"):
            a.entry.delete(0, "end")
            a.entry.insert(0, value)
        self.assertIsNone(a.pending)
        self.assertNotIn("Click again", a.status["text"])
        self.click(a, "Block")
        self.assertEqual(perform(a.path, a.actor, "show")["blocked"], [])
        self.click(a, "Block")
        self.assertEqual(perform(a.path, a.actor, "show")["blocked"], ["202"])

    def test_refocus_cancels_warning_even_when_data_is_unchanged(self):
        a = self.a
        # A withdrawn toplevel drops synthetic focus before Tk realizes it.
        self.root.update_idletasks()
        delivered = []
        a.root.bind("<FocusIn>", lambda event: delivered.append(event.widget), add="+")
        a.entry.insert(0, "202")
        self.click(a, "Block")
        self.assertIn("Click again", a.status["text"])
        a.root.event_generate("<FocusIn>")
        self.assertEqual(delivered, [a.root])
        self.assertIsNone(a.pending)
        self.assertNotIn("Click again", a.status["text"])
        self.assertEqual(a.entry.get(), "202")

    def test_saved_action_renders_committed_snapshot_once(self):
        from social_state import perform
        from unittest.mock import patch
        a = self.a
        a.entry.insert(0, "202")
        with patch("social_panel.perform", wraps=perform) as calls:
            self.click(a, "Add friend")
        self.assertEqual([c.args[2] for c in calls.call_args_list], ["request"])
        self.assertEqual(a.view, (a.actor, perform(a.path, a.actor, "show")))
        self.assertEqual(a.view[1]["outgoing"], ["202"])
        # Independent changes still need a fresh read when the operator refreshes.
        perform(a.path, "202", "accept", a.actor)
        self.click(a, "Refresh")
        self.assertEqual(a.view[1]["friends"], ["202"])

    def test_widgets(self):
        a, b = self.panels
        self.assertTrue(a.root.bind("<Escape>"))
        self.assertFalse(a.root.bind("<F8>"))
        a.entry.insert(0, "202")
        self.click(a, "Add friend")
        self.click(b, "Requests")
        self.select(b, "101")
        self.click(b, "Accept")
        self.click(a, "Refresh")
        self.select(a, "202")
        self.click(a, "Clan")
        a.entry.insert(0, "North")
        self.click(a, "Create clan")
        self.click(a, "Friends")
        self.select(a, "202")
        self.click(a, "Invite to clan")
        self.click(b, "Refresh")
        self.select(b, "1")
        self.click(b, "Join clan")
        self.select(b, "101")
        self.assertFalse(b.actions.winfo_children())
        self.click(a, "Clan")
        self.select(a, "202")
        self.click(a, "Promote")
        self.click(b, "Refresh")
        self.assertTrue(any("Deputy" in row[0] for row in b.rows))
        self.select(a, "202")
        self.click(a, "Transfer ownership")
        self.assertIn("confirm", a.status["text"])
        self.click(a, "Transfer ownership")
        self.click(b, "Refresh")
        self.select(b, "101")
        self.click(b, "Remove")
        self.click(b, "Remove")
        self.click(a, "Refresh")
        self.assertFalse(a.rows)
        self.click(b, "Disband")
        self.click(b, "Disband")
        self.click(b, "Friends")
        self.select(b, "101")
        self.click(b, "Block")
        self.click(b, "Block")
        self.click(b, "Blocked")
        self.select(b, "101")
        self.click(b, "Unblock")
        self.assertFalse(b.rows)
        self.assertFalse(a.root.winfo_ismapped() or b.root.winfo_ismapped())

    def test_native_owner(self):
        import ctypes
        from ctypes import wintypes
        from social_panel import attach
        user = ctypes.windll.user32
        self.root.update_idletasks()
        user.GetParent.restype = wintypes.HWND
        parent = user.GetParent(wintypes.HWND(self.root.winfo_id()))
        attach(self.a.root, parent, os.getpid())
        child = user.GetParent(wintypes.HWND(self.a.root.winfo_id()))
        user.GetWindow.restype = wintypes.HWND
        self.assertEqual(user.GetWindow(wintypes.HWND(child), 4), parent)
        self.assertFalse(self.a.root.winfo_ismapped())
        with self.assertRaises(RuntimeError):
            attach(self.b.root, parent, 0xFFFFFFFF)


if __name__ == "__main__" and sys.argv[1:] == ["--repeat-probe"]:
    import tkinter as tk
    from social_panel import Panel

    with tempfile.TemporaryDirectory() as tmp:
        root = tk.Tk()
        root.withdraw()
        win = tk.Toplevel(root)
        win.withdraw()
        Panel(win, Path(tmp) / "qa.sqlite3", "1010000001")
        root.update()
        received = []
        win.bind("<KeyPress>", lambda event: received.append(event.keysym))
        win.event_generate("<FocusIn>")
        root.update()
        win.event_generate("<KeyPress-F7>")
        if not win.winfo_exists() or received != ["F7"]:
            raise AssertionError("F7 closed the panel or was not delivered")
        win.event_generate("<KeyRelease-F7>")
        win.event_generate("<KeyPress-Escape>")
        if win.winfo_exists():
            raise AssertionError("Escape did not close the panel")
        root.destroy()
