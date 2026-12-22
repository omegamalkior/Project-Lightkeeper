"""One opt-in local chest at the default Haven landing. No new game RPCs. -AA"""
import asyncio
import math
import mmap
import struct
import time
from dataclasses import dataclass


# Local encounter choices, not original drop-table data. Keep the receipt ID
# stable across changes of playable character, balance, position and version.
HAVEN = 100101
LANDING = (-31.0, 6.0, 110.0)
RADIUS = 4.0
RECEIPT = "chest:haven:arrival"
XP = 100
HIDDEN, READY, OPENED, RETRY, STALE = range(5)
# Same-host UI only. No player ID, save path or reward selection crosses it.
# See loader/src/haven_chest.h. Four state words and a server heartbeat.
PAGE = struct.Struct("<5I")
WORD = struct.Struct("<I")


@dataclass(eq=False)
class Visit:
    """One existing player's status. The host supplies trusted movement updates."""
    chest_role: str
    avatar_id: object
    chest_space: int
    last_seen: float
    chest_seen: float
    chest_position: tuple | None


class Chest:
    """The gate event loop is the sole writer. Never accept values from the HUD."""
    def __init__(self, rewards, sessions, page):
        self.rewards, self.sessions, self.page = rewards, sessions, page
        self.version = WORD.unpack_from(page)[0] & ~1
        self.state = None
        self.beat = 0
        self.publish(None, HIDDEN, 0)

    def publish(self, owner, mode, amount):
        state = owner, mode, amount
        if self.state == state:
            return
        self.state = state
        self.version = (self.version + 2) & 0xffffffff or 2
        # While changing the owner, invalidate even a late click on an old prompt.
        WORD.pack_into(self.page, 0, self.version - 1)
        WORD.pack_into(self.page, 4, 0)
        WORD.pack_into(self.page, 8, mode)
        WORD.pack_into(self.page, 12, amount)
        WORD.pack_into(self.page, 0, self.version)

    def eligible(self):
        now = time.monotonic()
        # This panel is for one local player. Never guess between active avatars.
        active = [s for s in self.sessions.values()
                  if s.chest_role and now - s.last_seen <= 10]
        if len(active) != 1:
            return None
        s, = active
        if (not s.avatar_id or s.chest_space != HAVEN or s.chest_position is None
                or len(s.chest_position) != 3 or not 0 <= now - s.chest_seen <= 10
                or not all(math.isfinite(v) for v in s.chest_position)
                or math.dist(s.chest_position, LANDING) > RADIUS
                or not self.rewards.known(s.chest_role)):
            return None
        return s, s.avatar_id, s.chest_role

    def show_receipt(self, owner):
        paid = self.rewards.paid(owner[2], RECEIPT)
        if paid is None:
            return False
        if type(paid) is int and 0 < paid <= 0x7fffffff:
            self.publish(owner, OPENED, paid)
        else:
            self.publish(owner, STALE, 0)
        return True

    def tick(self):
        self.beat = (self.beat + 1) & 0xffffffff
        WORD.pack_into(self.page, 16, self.beat)
        request = WORD.unpack_from(self.page, 4)[0]
        if request:
            WORD.pack_into(self.page, 4, 0)
        owner = self.eligible()
        if owner is None:
            self.publish(None, HIDDEN, 0)
            return
        if self.show_receipt(owner):
            return
        if self.state[0] != owner:
            self.publish(owner, READY, XP)
            return
        if request != self.version or self.state[1] not in (READY, RETRY):
            return
        try:
            # XP, level and the role's receipt are one atomic disk replacement.
            self.rewards.award(owner[2], RECEIPT, XP)
        except OSError:
            self.publish(owner, RETRY, XP)
        except (RuntimeError, ValueError, OverflowError):
            self.publish(owner, STALE, 0)
        else:
            # Confirm the stored receipt, including when another handler has
            # already delivered this grant. Never report an unpaid success.
            if not self.show_receipt(owner):
                self.publish(owner, STALE, 0)

    async def run(self):
        try:
            while True:
                self.tick()
                await asyncio.sleep(0.1)
        finally:
            self.publish(None, HIDDEN, 0)
            self.page.close()


def open_chest(rewards, sessions, port):
    page = mmap.mmap(-1, PAGE.size, tagname=fr"Local\LightkeeperChest{port}")
    return Chest(rewards, sessions, page)
