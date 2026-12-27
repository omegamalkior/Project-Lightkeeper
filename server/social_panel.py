"""Local social window owned by the Windows loader. No online identity or messages."""
import ctypes
import os
from pathlib import Path
import sqlite3
import sys
import tkinter as tk

sys.path.insert(0, str(Path(__file__).resolve().parent))
from social_state import perform, role

INK, CARD, LIGHT, DIM, MINT = "#101922", "#203140", "#f4f7fa", "#afc5d4", "#81e4ce"


def label(parent, text, size=10, color=LIGHT):
    return tk.Label(parent, text=text, fg=color, bg=INK, font=("Segoe UI", size))


def button(parent, text, handler, active=False):
    return tk.Button(parent, text=text, command=handler, relief="flat", bd=0,
                     padx=10, pady=6, font=("Segoe UI", 10, "bold"),
                     bg=MINT if active else CARD, fg=INK if active else LIGHT,
                     activebackground=LIGHT, activeforeground=INK, cursor="hand2")


class Panel:
    def __init__(self, root, path, actor, on_close=None):
        self.root, self.path, self.actor = root, path, role(actor)
        self.page, self.pending = "Friends", None
        root.title("Lightkeeper  /  Social")
        root.configure(bg=INK, padx=18, pady=14)
        root.minsize(520, 440)
        self.view = None
        close = on_close or root.destroy
        root.protocol("WM_DELETE_WINDOW", close)
        root.bind("<Escape>", lambda _: close())
        root.bind("<FocusOut>", self.blur)
        root.bind("<FocusIn>", self.refocus)
        bar = tk.Frame(root, bg=INK)
        bar.pack(fill="x")
        label(bar, "Social", 19).pack(side="left")
        button(bar, "Close", close).pack(side="right")
        label(bar, "Local role  " + actor, 10, MINT).pack(side="right", padx=10)
        self.tabs = tk.Frame(root, bg=INK)
        self.tabs.pack(fill="x", pady=10)
        self.body = tk.Frame(root, bg=INK)
        self.body.pack(fill="both", expand=True)
        self.status = label(root, "Select a row for actions.", 10, DIM)
        self.status.pack(fill="x", pady=(8, 0))
        self.refresh()

    def blur(self, event):
        if event.widget is self.root:
            self.cancel_confirmation()

    def cancel_confirmation(self):
        if self.pending:
            self.pending = None
            self.status.configure(text="Confirmation cancelled.", fg=DIM)
        return True  # Accept the edit when called as the entry validator.

    def refocus(self, event):
        if event.widget is self.root:
            self.refresh(only_changes=True)

    def refresh(self, page=None, *, only_changes=False):
        self.cancel_confirmation()
        try:
            state = perform(self.path, self.actor, "show")
        except (sqlite3.Error, ValueError) as exc:
            self.view, self.rows = None, []
            for frame in (self.tabs, self.body):
                for child in frame.winfo_children():
                    child.destroy()
            button(self.tabs, "Refresh", self.refresh).pack(side="right")
            self.status.configure(text=str(exc), fg="#ffac95")
            return
        if only_changes and self.view == (self.actor, state):
            return
        self._render(state, page)

    def _render(self, state, page):
        self.view = (self.actor, state)
        self.page = page or self.page
        for frame in (self.tabs, self.body):
            for child in frame.winfo_children():
                child.destroy()
        for name in ("Friends", "Requests", "Clan", "Blocked"):
            count = len(state["incoming"]) + len(state["invitations"])
            caption = name + (f" ({count})" if name == "Requests" and count else "")
            button(self.tabs, caption, lambda n=name: self.refresh(n),
                   name == self.page).pack(side="left", padx=(0, 4))
        button(self.tabs, "Refresh", self.refresh).pack(side="right")
        self.status.configure(text="Select a row for actions.", fg=DIM)
        clan = state["clan"]
        officer = clan and clan["rank"] in ("owner", "deputy")
        rows = []
        if self.page == "Friends":
            self.entry_row("Role ID", [("request", "Add friend"), ("block", "Block")])
            for who in state["friends"]:
                options = [("remove", "Remove friend"), ("block", "Block")]
                if officer and who not in clan["members"]:
                    options.insert(0, ("invite", "Invite to clan"))
                rows.append((f"Friend     /     {who}", who, options))
        elif self.page == "Blocked":
            rows = [(f"Blocked     /     {who}", who, [("unblock", "Unblock")])
                    for who in state["blocked"]]
        elif self.page == "Requests":
            for who in state["incoming"]:
                rows.append((f"Friend request from {who}", who,
                             [("accept", "Accept"), ("decline", "Decline"), ("block", "Block")]))
            for who in state["outgoing"]:
                rows.append((f"Sent to {who}", who, [("cancel", "Cancel request")]))
            for inv in state["invitations"]:
                rows.append((f"Clan #{inv['id']}  /  {inv['name']}  /  from {inv['sender']}",
                             str(inv["id"]), [("join", "Join clan"), ("reject", "Decline")]))
        elif not clan:
            self.entry_row("Clan name", [("create", "Create clan")])
            label(self.body, "Check Requests for invitations.", color=DIM).pack(anchor="w")
        else:
            title = tk.Frame(self.body, bg=INK)
            title.pack(fill="x")
            owner = clan["rank"] == "owner"
            action = "disband" if owner else "leave"
            button(title, action.title(), lambda: self.act(action)).pack(side="right")
            label(title, f"#{clan['id']}   {clan['name']}   /   {clan['rank']}", 11, MINT).pack(side="left")
            if officer:
                self.entry_row("Role ID", [("invite", "Invite"), ("revoke", "Revoke")])
            for who, rank in clan["members"].items():
                options = []
                if who != self.actor:
                    if owner:
                        change = "promote" if rank == "member" else "demote"
                        options.extend([(change, change.title()), ("transfer", "Transfer ownership")])
                    if owner or (officer and rank == "member"):
                        options.append(("kick", "Remove"))
                rows.append((f"{rank.title()}     /     {who}" + ("  (you)" if who == self.actor else ""),
                             who, options))
        self.rows = rows
        self.actions = tk.Frame(self.body, bg=INK, height=40)
        self.actions.pack(side="bottom", fill="x", pady=(8, 0))
        self.actions.pack_propagate(False)
        if not rows:
            label(self.body, "Nothing here yet", 12, DIM).pack(expand=True)
            return
        scroll = tk.Scrollbar(self.body)
        scroll.pack(side="right", fill="y")
        self.listbox = tk.Listbox(self.body, bg=CARD, fg=LIGHT, selectbackground=MINT,
                                  selectforeground=INK, relief="flat", highlightthickness=0,
                                  exportselection=False, font=("Segoe UI", 12), height=5,
                                  yscrollcommand=scroll.set)
        self.listbox.pack(fill="both", expand=True)
        scroll.configure(command=self.listbox.yview)
        for text, _, _ in rows:
            self.listbox.insert("end", "   " + text)
        self.listbox.bind("<<ListboxSelect>>", self.select)

    def entry_row(self, prompt, options):
        frame = tk.Frame(self.body, bg=INK)
        frame.pack(fill="x", pady=8)
        label(frame, prompt, color=DIM).pack(side="left")
        self.entry = tk.Entry(frame, bg=CARD, fg=LIGHT, insertbackground=MINT,
                              relief="flat", font=("Segoe UI", 12), width=12)
        self.entry.configure(validate="key", validatecommand=self.cancel_confirmation)
        self.entry.pack(side="left", fill="x", expand=True, padx=8, ipady=5)
        for action, caption in options:
            button(frame, caption, lambda a=action: self.act(a, self.entry.get().strip())).pack(
                side="left", padx=2)

    def select(self, event=None):
        self.cancel_confirmation()
        for child in self.actions.winfo_children():
            child.destroy()
        for index in self.listbox.curselection():
            text, arg, options = self.rows[index]
            self.status.configure(text=text, fg=DIM)
            for action, caption in options:
                button(self.actions, caption, lambda a=action: self.act(a, arg)).pack(
                    side="left", padx=(0, 5))

    def act(self, action, arg=None):
        if self.view is None:
            return
        if action in ("kick", "transfer", "leave", "disband", "block", "remove"):
            if self.pending != (action, arg):
                self.pending = (action, arg)
                self.status.configure(text=f"Click again to confirm {action} {arg or ''}", fg="#ffd994")
                return
        self.pending = None
        try:
            state = perform(self.path, self.actor, action, arg, expected_view=self.view)
        except (ValueError, sqlite3.Error) as exc:
            self.refresh()
            self.status.configure(text=str(exc), fg="#ffac95")
            return
        # The write already returns the committed view. Reopening the database
        # here would read the same lists twice for a single click.
        self._render(state, "Clan" if action == "join" else None)
        self.status.configure(text="Saved locally", fg=MINT)


def attach(root, hwnd, pid):
    from ctypes import wintypes as wt
    user = ctypes.WinDLL("user32", use_last_error=True)
    owner = wt.HWND(hwnd)

    def alive():
        current = wt.DWORD()
        user.GetWindowThreadProcessId(owner, ctypes.byref(current))
        return current.value == pid

    if not alive():
        raise RuntimeError("Loader window closed")
    root.update_idletasks()
    user.GetParent.restype = wt.HWND
    user.GetForegroundWindow.restype = wt.HWND
    user.GetActiveWindow.restype = wt.HWND
    user.GetWindow.restype = wt.HWND
    frame = wt.HWND(user.GetParent(wt.HWND(root.winfo_id())))
    ctypes.set_last_error(0)
    user.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    if not user.SetWindowLongPtrW(frame, -8, owner) and ctypes.get_last_error():
        raise ctypes.WinError(ctypes.get_last_error())
    bounds = wt.RECT()
    user.GetClientRect(owner, ctypes.byref(bounds))
    point = wt.POINT(max(0, (bounds.right - 600) // 2), max(0, (bounds.bottom - 500) // 2))
    user.ClientToScreen(owner, ctypes.byref(point))
    root.geometry("600x500")
    root.update_idletasks()
    user.SetWindowPos(frame, None, point.x, point.y, 0, 0, 0x0015)

    def check():
        if alive():
            root.after(750, check)
        else:
            root.destroy()
    check()

    def close():
        # Only hand focus back when this panel still owns it. Never raise a
        # minimized loader or take focus back from an unrelated window.
        if (alive() and user.GetWindow(frame, 4) == hwnd and not user.IsIconic(owner)
                and user.GetActiveWindow() == frame.value
                and user.GetForegroundWindow() in (None, frame.value)):
            user.SetActiveWindow(owner)
        root.destroy()
    return close


if __name__ == "__main__":
    window = tk.Tk()
    window.withdraw()
    runtime = Path(__file__).resolve().parents[1] / "runtime"
    runtime.mkdir(exist_ok=True)
    close = attach(window, int(sys.argv[1]), int(sys.argv[2]))
    Panel(window, runtime / "social.sqlite3", os.environ["LIGHTKEEPER_ROLE"], close)
    window.deiconify()
    window.mainloop()
