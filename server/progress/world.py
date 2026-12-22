"""Role-local map checkpoints. Never persist a partial movement sample."""
import math
import os
import struct
import time

from .store import Conflict, InvalidSave


def position(value):
    if (isinstance(value, (tuple, list)) and len(value) == 3
            and all(type(n) in (int, float) and abs(n) <= 3.4028234663852886e38 for n in value)):
        return list(value)
    raise ValueError("Expected three finite coordinates")


def read_position(parse, fields, avatar):
    """Require an absolute update for the active avatar, with matching nested ID."""
    if not avatar or fields.get(1) != [avatar] or len(fields.get(2, ())) != 1:
        return None
    try:
        info = parse(fields[2][0])
        if info.get(9, [avatar]) != [avatar] or len(info.get(4, ())) != 1:
            return None
        coords = parse(info[4][0])
        for code, keys in (("<d", (4, 5, 6)), ("<f", (1, 2, 3))):
            if all(len(coords.get(i, ())) == 1 for i in keys):
                return position([struct.unpack(code, coords[i][0])[0] for i in keys])
    except (ValueError, TypeError, IndexError, struct.error):
        return None
    return None


def spawn_position(space, world):
    if type(space) is not int or not 0 < space <= 0x7fffffff:
        raise ValueError("Invalid map")
    # An explicit override is also the escape route from a bad checkpoint.
    key = f"DRGATE_SPAWN_{space}"
    if key not in os.environ and space == int(os.getenv("DRGATE_SPACENO", "100101")):
        key = "DRGATE_SPAWN"
    if key in os.environ:
        return position([float(v) for v in os.environ[key].split(",")])
    saved = world.get("positions", {}).get(str(space))
    if saved is not None:
        return position(saved)
    if space == 100101:
        return [-31.0, 6.0, 110.0]
    raise ValueError("No checkpoint or configured spawn for this map")


class Checkpoints:
    """Coalesce updates. Two nearby observations must span a quiet interval."""

    def __init__(self, profile, role, space, start):
        self.profile = profile
        self.role = role
        self.space = space
        self.last = position(start)
        self.candidate = None
        self.next_save = 0
        self.stale = False

    def observe(self, xyz):
        if self.stale:
            return False
        now = time.monotonic()
        if xyz is None or now < self.next_save or math.dist(xyz, self.last) < 1:
            self.candidate = None
            return False
        if (not self.candidate or now - self.candidate[1] > 4
                or math.dist(xyz, self.candidate[0]) > 0.5):
            self.candidate = (position(xyz), now)
            return False
        if now - self.candidate[1] < 1:
            return False
        self.next_save = now + 10
        self.candidate = None
        point = position(xyz)

        def commit(draft):
            world = draft.system("world")
            world["space"] = self.space
            world.setdefault("positions", {})[str(self.space)] = point
            return True

        try:
            saved = self.profile.transact(self.role, commit)
        except (Conflict, InvalidSave):
            self.stale = True
            raise
        self.last = point
        return saved
