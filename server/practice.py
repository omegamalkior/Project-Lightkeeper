"""Offline single-target range. Takes a user's own decoded layout, never a save."""
import argparse
from dataclasses import dataclass
import json
import math
from pathlib import Path
import struct
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import mpack


def number(value):
    if type(value) not in (float, int) or not math.isfinite(value):
        raise ValueError("Expected a finite number")
    return float(value)


@dataclass(frozen=True)
class Placement:
    position: tuple
    hp_ratio: float
    shield_ratio: float


def read_layout(path):
    """Only unparented, start-enabled stakes with a complete world position."""
    data = path.read_bytes()
    if path.suffix.lower() == ".json":
        layout = json.loads(data)
    else:
        layout, = mpack.unpack_all(data)
    stakes = []
    for entity in layout["Entities"].values():
        edit = entity.get("Edit", {})
        if entity.get("Type") != "DamageStatisticsStake" or edit.get("isStartEntity") is not True:
            continue
        if edit.get("parent"):
            continue
        props = entity["Property"]
        position = props["position"]
        if not isinstance(position, (list, tuple)) or len(position) != 3:
            raise ValueError("Expected three position coordinates")
        hp = number(props["initHpRatio"])
        shield = number(props["initShieldRatio"])
        if not 0 < hp <= 1 or not 0 <= shield <= 1:
            raise ValueError("Invalid initial health or shield ratio")
        point = tuple(map(number, position))
        if point[2] == 0:
            raise ValueError("Stake is on the practice origin plane")
        stakes.append(Placement(point, hp, shield))
    if len(stakes) != 1:
        raise ValueError(f"Expected one active, unparented stake, found {len(stakes)}")
    return stakes[0]


class PracticeRange:
    """One local encounter. Limits and hit geometry are test rules, not balance data."""
    max_hp = 100.0
    max_shield = 25.0
    shot_damage = 30.0
    radius = 1.0

    def __init__(self, placement):
        self.placement = placement
        self.generation = 0
        self.spawn()

    def spawn(self):
        self.generation += 1
        self.last_shot = 0
        self.hp = self.max_hp * self.placement.hp_ratio
        self.shield = self.max_shield * self.placement.shield_ratio

    def properties(self):
        return dict(position=list(self.placement.position), hp=self.hp, maxhp=self.max_hp,
                    shield=self.shield, maxshield=self.max_shield)

    def fire(self, generation, shot, aim):
        """Intersect a ray from the practice origin with a flat disc at the stake's Z."""
        if type(generation) is not int or generation != self.generation:
            return "stale", 0.0
        if type(shot) is not int or shot <= self.last_shot:
            return "duplicate", 0.0
        if not self.hp:
            return "down", 0.0
        dx, dy, dz = map(number, aim)
        if dz == 0:
            raise ValueError("Aim must cross a depth plane")
        x, y, z = self.placement.position
        self.last_shot = shot
        scale = z / dz
        if scale <= 0 or math.hypot(dx * scale - x, dy * scale - y) > self.radius:
            return "miss", 0.0
        absorbed = min(self.shield, self.shot_damage)
        lost = min(self.hp, self.shot_damage - absorbed)
        self.shield -= absorbed
        self.hp -= lost
        return ("hit" if self.hp else "destroyed"), absorbed + lost


def check(target):
    x, y, z = target.placement.position
    gen = target.generation
    print("Spawned one target. HP %.2f  Shield %.2f" % (target.hp, target.shield))
    for shot, aim in [(1, (x + 2 * target.radius, y, z)), (2, (x, y, z)), (2, (x, y, z))]:
        event, damage = target.fire(gen, shot, aim)
        print(f"{event}: {damage:g} damage, HP {target.hp:g}, shield {target.shield:g}")


def window(target):
    import tkinter as tk
    root = tk.Tk()
    root.title("Lightkeeper | Offline practice")
    view = tk.Canvas(root, width=760, height=460, bg="#101b26", highlightthickness=0,
                     cursor="crosshair")
    view.pack(fill="both", expand=True)
    root.minsize(480, 340)
    x, y, z = target.placement.position
    message = "Click the target to fire"

    def geometry():
        width, height = view.winfo_width(), view.winfo_height()
        unit = min(width, height) * 0.18 / target.radius
        return width / 2, height / 2, unit

    def draw(event=None):
        view.delete("all")
        cx, cy, unit = geometry()
        view.create_text(cx, 30, text="LIGHTKEEPER   /   OFFLINE PRACTICE", fill="#79e6c7")
        view.create_text(cx, 60, text=f"HP  {target.hp:g}      SHIELD  {target.shield:g}",
                         fill="white", font=("Segoe UI", 14, "bold"))
        if target.hp:
            for fraction, color in [(1, "#63d4ce" if target.shield else "#ee956e"),
                                    (.84, "#1c3444"), (.60, "#e7edf4"), (.5, "#1c3444"),
                                    (.22, "#ff9068")]:
                r = unit * target.radius * fraction
                view.create_oval(cx-r, cy-r, cx+r, cy+r, fill=color, outline="")
        view.create_text(cx, cy*2-56, text=message, fill="#ffffff", font=("Segoe UI", 13))
        view.create_text(cx, cy*2-26, text="R   Reset target     /     Esc   Close", fill="#aed2df")

    def click(event):
        nonlocal message
        cx, cy, unit = geometry()
        aim = x + (event.x - cx) / unit, y - (event.y - cy) / unit, z
        result, damage = target.fire(target.generation, target.last_shot + 1, aim)
        message = f"{result.capitalize()}   /   {damage:g} damage"
        draw()

    def reset(event):
        nonlocal message
        target.spawn()
        message = "Target ready"
        draw()

    view.bind("<Configure>", draw)
    view.bind("<Button-1>", click)
    root.bind("<r>", reset)
    root.bind("<Escape>", lambda event: root.destroy())
    root.mainloop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("layout", type=Path, help="one decoded .etsb or JSON layout")
    parser.add_argument("--window", action="store_true", help="open the local practice view")
    args = parser.parse_args()
    try:
        target = PracticeRange(read_layout(args.layout))
        if args.window:
            window(target)
        else:
            check(target)
    except (OSError, ValueError, IndexError, TypeError, AttributeError, KeyError,
            struct.error, OverflowError) as error:
        parser.error(f"Cannot use this layout: {error}")


if __name__ == "__main__":
    main()
