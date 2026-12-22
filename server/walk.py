"""Opt-in, single-player Haven dialogue. The server owns every checkpoint. -AA"""
import math
import os
from pathlib import Path
import secrets
import time

from mission import load_archive, session_class


def prepare(server_dir):
    for key, expected in (("SPACENO", "100101"), ("AVATAR", "1"), ("AVATAR_CLASS", "PlayerAvatar"),
                          ("RELIQUARY", "108"), ("TELEPORT", "OnTeleportIn")):
        if os.getenv("DRGATE_" + key, expected) != expected:
            raise ValueError("Use the default Haven map and player settings.")
    folder = Path(server_dir).resolve().parent / "runtime" / "haven-dialogue"
    folder.mkdir(parents=True, exist_ok=True)
    os.environ["DRGATE_DB"] = str(folder / "avatars.json")


def install(gate, archive):
    mission = load_archive(archive)
    folder = Path(gate.DB.path).parent
    display, action = folder / "panel.txt", folder / "advance.txt"
    display.unlink(missing_ok=True)
    action.unlink(missing_ok=True)
    active = None

    class DialogueSession(session_class(gate, mission)):
        def avatar_login(self, roleid):
            nonlocal active
            super().avatar_login(roleid)
            active = self
            self.token = None
            self.last_panel = None
            self.last_write = 0
            self.panel_tick()

        def prompt(self):
            state = self.progress()
            if not state:
                return ("accept", mission.key), f"{mission.title}\nF8  Accept mission"
            step, line = state["step"], state.get("line", 0)
            if step == len(mission.steps):
                selected = mission.name if state["equipped"] else "starting character"
                return ("equip", state["equipped"]), (
                    f"{mission.title}  |  Complete\n{mission.name} unlocked  |  Next login: {selected}"
                    "\nF8  Switch next login character")
            marker = mission.points[step]
            header = f"{step+1}/{len(mission.steps)}   {mission.steps[step]}"
            if self.position is None:
                return None, header + "\nMove in Haven to locate the objective."
            distance = math.dist(self.position, marker.xyz)
            radius = min(marker.radius, 1.65) if step in (1, 2) else marker.radius
            if distance > radius:
                delta = tuple(b-a for a, b in zip(self.position, marker.xyz))
                return None, (f"{header}\n{marker.name}  |  {distance:.1f} away"
                              f"  |  X {delta[0]:+.1f}   Y {delta[1]:+.1f}   Z {delta[2]:+.1f}")
            scene = mission.conversations[step]
            if line:
                actor, speech = scene[line-1]
                header += f"\n{actor}  |  {speech}"
            if line < len(scene):
                verb = "Next" if line else "Listen" if step == 1 else "Talk"
            elif step == 0:
                verb = "Confirm arrival"
            elif step == len(mission.steps)-1:
                verb = f"Recruit {mission.name}"
            else:
                verb = "Continue"
            return (step, line), f"{header}\nF8  {verb}"

        def panel_tick(self):
            if self is not active or time.monotonic() - self.last_seen > 10:
                return
            now = time.monotonic()
            try:
                expected, _ = self.prompt()
                if action.exists():
                    with action.open("rb") as f:
                        ticket = f.read(33)
                    action.unlink()
                    if (self.token and expected is not None and self.key == expected
                            and ticket == self.token):
                        self.token = None
                        if expected[0] == "accept":
                            self.accept()
                        elif expected[0] == "equip":
                            self.equip(not expected[1])
                        else:
                            self.interact(expected[0])
                key, text = self.prompt()
                if text == self.last_panel and self.token and now - self.last_write < 1:
                    return
                if key != getattr(self, "key", None) or not self.token:
                    self.token = secrets.token_hex(16).encode("ascii")
                self.key = key
                tmp = display.with_suffix(".tmp")
                tmp.write_bytes(self.token + b"\n" + text.encode("utf-8"))
                tmp.replace(display)
                self.last_panel, self.last_write = text, now
            except (OSError, ValueError) as error:
                self.token = None
                if not getattr(self, "reported", False):
                    self.log(f"Haven panel or checkpoint unavailable: {type(error).__name__}")
                    self.reported = True

        def keepalive(self):
            super().keepalive()
            self.panel_tick()

    gate.GateSession = DialogueSession
    return mission
