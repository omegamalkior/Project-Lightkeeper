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


def _world_loaded(player):
    """Optional world adapters signal readiness after sending their initial roster."""
    member = player.haven_member
    if member and member.world is not None and player.space is member.world:
        player.haven.ready(player, member.eid)


@dataclass(eq=False)
class Member:
    player: object
    role: int
    eid: bytes
    guid: int
    props: dict
    position: tuple
    stamp: int
    world: object = None
    direction: tuple = (0., 0., 0.)
    last_stamp: int | None = None
    ready: bool = False
    teleported: bool = False


class Haven:
    """One shared map per local emulator, confined to its event loop."""

    def __init__(self, space, clock):
        self.space = space
        self.clock = clock
        self.members = {}
        self.pending = {}

    @staticmethod
    def appearance(props):
        # Only project visible character data, never arbitrary local experiment fields.
        keys = ("uid", "name", "charid", "level", "bodyType", "pronoun", "voice",
                "hp", "maxhp", "shield", "maxshield", "Reliquary_nowReliquaryID", "Role_roleID")
        return {k: props[k] for k in keys if k in props}

    def teleport(self, player, args):
        eid, props = player._haven_avatar
        if player.haven_member:
            self.leave(player, clear_view=True)
            player._haven_avatar = (eid, props)
            player._haven_retired = False
        if args[0] != 100101:
            return args
        m = Member(player, props["uid"], eid, player.guids[eid], props, tuple(args[2]), self.clock())
        if getattr(player, "space_id", None) == args[1] and getattr(player, "spaceno", None) == args[0]:
            # Fast-travel handlers use this ID for subsequent in-space entities.
            player.space_id = self.space
        if len(args) > 3 and type(args[3]) in (int, float) and abs(args[3]) <= 3.4028234e38:
            m.direction = (args[3], 0., 0.)
        # Keep per-client load flags and entities separate. Only the space ID is shared.
        hooks = getattr(player, "on_space_loaded_hooks", None)
        world = getattr(player, "space", None)
        if (isinstance(hooks, list) and getattr(world, "spaceno", None) == args[0]
                and hasattr(world, "loaded") and isinstance(args[1], str)
                and getattr(world, "spaceid", None) == args[1].encode()):
            world.spaceid = self.space.encode()
            m.world = world
            if _world_loaded not in hooks:
                player.on_space_loaded_hooks = [*hooks, _world_loaded]
        # A superseded load must never revive after the newer player leaves.
        previous = self.pending.get(m.role)
        if previous:
            self.leave(previous.player)
        player.haven_member = self.pending[m.role] = m
        return (args[0], self.space, *args[2:])

    def ready(self, player, eid):
        m = player.haven_member
        if m is None or m.eid != eid or m.ready:
            return
        if m.world is not None and (player.space is not m.world or not m.world.loaded):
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
        player._haven_avatar = None
        player.haven_member = None
        if m is None:
            return
        # A superseded player must no longer drive a mission or save a checkpoint.
        player._haven_retired = True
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
                # Some world adapters send yaw alone. Retain omitted axes.
                direction = parse(info[5][0])
                values = tuple(struct.unpack("<f", direction[i][0])[0] if i in direction else prior
                               for i, prior in enumerate(angles, 1))
                if all(math.isfinite(v) for v in values):
                    angles = values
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
        return True
