"""Withdrawn Tk widgets in a noninteractive Windows session. No desktop input."""
import os
from pathlib import Path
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

    def test_widgets(self):
        a, b = self.panels
        self.assertTrue(a.root.bind("<F7>"))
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
