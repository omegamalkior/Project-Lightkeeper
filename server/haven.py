"""Opt-in local Haven roster. No sockets or account state. -AA"""
from dataclasses import dataclass
import math
import struct


def vector(parse, raw, widths):
    fields = parse(raw)
    for start, code in widths:
        if all(len(fields.get(i, ())) == 1 for i in range(start, start + 3)):
            values = tuple(struct.unpack(code, fields[i][0])[0] for i in range(start, start + 3))
            if all(math.isfinite(v) for v in values):
                return values
    return None


@dataclass(eq=False)
class Member:
    player: object
    role: int
    eid: bytes
    guid: int
    props: dict
    position: tuple
    stamp: int
    direction: tuple = (0., 0., 0.)
    last_stamp: int | None = None
    ready: bool = False


class Haven:
    """One shared map per local emulator, confined to its event loop."""

    def __init__(self, space, clock):
        self.space = space
        self.clock = clock
        self.members = {}
        self.pending = {}

    def enter(self, player, props, spawn):
        eid = player.avatar_id
        m = Member(player, props["uid"], eid, player.guids[eid], dict(props), tuple(spawn), self.clock())
        # A superseded load must never revive after the newer player leaves.
        previous = self.pending.get(m.role)
        if previous:
            previous.player.haven_member = None
        player.haven_member = self.pending[m.role] = m

    def ready(self, player, eid):
        m = player.haven_member
        if m is None or m.eid != eid or m.ready:
            return
        if self.pending.get(m.role) is not m:
            return
        del self.pending[m.role]
        old = self.members.get(m.role)
        if old:
            self.leave(old.player, clear_view=True)
        m.ready = True
        others = list(self.members.values())
        self.members[m.role] = m
        for peer in others:
            player.show_peer(peer, self.space)
            peer.player.show_peer(m, self.space)

    def leave(self, player, *, clear_view=False):
        m = player.haven_member
        player.haven_member = None
        if m is None:
            return
        if self.pending.get(m.role) is m:
            del self.pending[m.role]
        if self.members.get(m.role) is not m:
            return
        del self.members[m.role]
        for peer in self.members.values():
            peer.player.hide_peer(m)
            if clear_view:
                player.hide_peer(peer)

    def move(self, player, fields, parse):
        # ForwardPosInfo contains either compressed deltas or an absolute
        # Position. Never interpret a missing delta base as the origin.
        m = player.haven_member
        if m is None or fields.get(1) != [m.eid] or len(fields.get(2, ())) != 1:
            return
        try:
            info = parse(fields[2][0])
            if info.get(9, [m.eid]) != [m.eid] or len(info.get(4, ())) != 1:
                return
            xyz = vector(parse, info[4][0], ((4, "<d"), (1, "<f")))
            if xyz is None or any(abs(v) > 1e7 for v in xyz):
                return
            angles = m.direction
            if 5 in info:
                angles = vector(parse, info[5][0], ((1, "<f"),)) or angles
            stamp = info.get(18, info.get(7, [None]))[0]
            if stamp is not None:
                if not isinstance(stamp, int) or not 0 <= stamp <= 0xffffffff:
                    return
                if m.last_stamp is not None and not 0 < (stamp - m.last_stamp) % 2**32 < 2**31:
                    return
                m.last_stamp = stamp
        except (IndexError, ValueError, TypeError, struct.error):
            return
        m.position, m.direction = xyz, angles
        # A burst can deliver several distinct samples in one millisecond.
        now = self.clock()
        m.stamp = now if 0 < (now - m.stamp) % 2**32 < 2**31 else (m.stamp + 1) % 2**32
        if self.members.get(m.role) is m:
            for peer in self.members.values():
                if peer is not m:
                    peer.player.move_peer(m)
