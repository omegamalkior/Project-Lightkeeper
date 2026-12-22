"""Optional local server mode. Only map positions can advance the trial. -AA"""
import math
import os
from pathlib import Path
import time

from mission import load_archive, session_class


def prepare(server_dir):
    # This mode uses an isolated test account database, even in a checkout with other saves.
    if os.getenv("DRGATE_SPACENO","100101") != "100101":
        raise ValueError("The Haven trial requires the normal Tower map.")
    if os.getenv("DRGATE_AVATAR","1") != "1" or os.getenv("DRGATE_AVATAR_CLASS","PlayerAvatar") != "PlayerAvatar":
        raise ValueError("Use the default player entity for this trial.")
    if os.getenv("DRGATE_RELIQUARY","108") != "108" or os.getenv("DRGATE_TELEPORT","OnTeleportIn") != "OnTeleportIn":
        raise ValueError("Use the standard starting character and map entry for this trial.")
    folder = Path(server_dir).resolve().parent / "runtime" / "haven-trial"
    folder.mkdir(parents=True, exist_ok=True)
    os.environ["DRGATE_DB"] = str(folder / "trial-avatars.json")


def install(gate, archive):
    """Install before the server creates its first player."""
    mission = load_archive(archive)

    class WalkingSession(session_class(gate, mission)):
        # Short dwell times stand in for unverified original interaction callbacks.
        entered = None
        warned = False

        def avatar_login(self, roleid):
            self.entered = None
            self.warned = False
            super().avatar_login(roleid)
            if self.panel:
                self.panel.select(self)
            self.hint()

        def hint(self):
            n = self.progress().get("step", 0)
            if n == len(mission.steps):
                self.log("Haven trial complete. Companion unlocked. Selection applies at login.")
            else:
                self.log(f"Haven trial {n+1}/5: {mission.steps[n]}  {mission.points[n].xyz}")

        def on_game_update_pos_info(self, fields):
            if self.role is None or fields.get(1) != [self.avatar_id]:
                return
            self.position = None
            super().on_game_update_pos_info(fields)
            if self.position is None:
                self.entered = None
                if not self.warned:
                    self.log("Haven trial needs absolute XYZ positions. Waiting for a supported update.")
                    self.warned = True
                return
            if self.panel:
                return  # explicit confirmation replaces the proximity timer
            n = self.progress().get("step", 0)
            if n >= len(mission.steps):
                return
            marker = mission.points[n]
            # Avoid accidental progress where two radar circles overlap in the hall.
            radius = min(marker.radius, 1.65) if n in (1, 2) else marker.radius
            if math.dist(self.position, marker.xyz) > radius:
                self.entered = None
                return
            now = time.monotonic()
            if self.entered is None or self.entered[0] != n or now-self.entered[2] > 4.0:
                self.entered = (n, now, now)
                return
            self.entered = (n, self.entered[1], now)
            if now-self.entered[1] >= (1,3,2,2,3)[n] and self.interact(n):
                self.entered = None
                self.hint()

        on_update_pos_info = on_game_update_pos_info

    WalkingSession.panel = None
    gate.GateSession = WalkingSession
    return mission
