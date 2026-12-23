"""Role-local map checkpoints. Never persist a partial movement sample."""
import math
import time

from .store import Conflict, InvalidSave


def position(value):
    if (isinstance(value, (tuple, list)) and len(value) == 3
            and all(type(n) in (int, float) and abs(n) <= 3.4028234663852886e38 for n in value)):
        return list(value)
    raise ValueError("Expected three finite coordinates")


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
