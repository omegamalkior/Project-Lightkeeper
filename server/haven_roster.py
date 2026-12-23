"""Local Haven membership and accepted movement samples. No I/O. -A"""
from dataclasses import dataclass, field

_NUM = (int, float)
_MAX_COORD = 1e7
_MAX_FLOAT32 = 3.4028234e38
_U32 = 0xffffffff
_HALF_U32 = 0x80000000
_APPEARANCE_KEYS = (
    "uid", "name", "charid", "level", "bodyType", "pronoun", "voice",
    "hp", "maxhp", "shield", "maxshield", "Reliquary_nowReliquaryID", "Role_roleID",
)


def _valid_pos(position):
    if not isinstance(position, (tuple, list)) or len(position) != 3:
        return None
    x, y, z = position
    if (type(x) in _NUM and abs(x) <= _MAX_COORD
            and type(y) in _NUM and abs(y) <= _MAX_COORD
            and type(z) in _NUM and abs(z) <= _MAX_COORD):
        return (x, y, z)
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
    checkpoint_at_load: tuple | None = None
    buffered: bool = False
    reposition: tuple | None = None
    # Visibility is directional during a join. Keep the exact entry for each role.
    visible: dict = field(default_factory=dict, init=False, repr=False)

    def show(self, peer, space):
        prior = self.visible.get(peer.role)
        if prior is peer:
            return
        if prior is not None:
            # A replacement can enter while the old departure is still notifying peers.
            self.hide(prior)
            if self.player.haven_member is not self or peer.player.haven_member is not peer:
                return
        # Callbacks can synchronously move or detach either participant.
        self.visible[peer.role] = peer
        self.player.show_peer(peer, space)

    def hide(self, peer):
        if self.visible.get(peer.role) is peer:
            del self.visible[peer.role]
            self.player.hide_peer(peer)

    def checkpoint(self):
        """The optional save adapter must belong to this character and map."""
        tracker = getattr(self.player, "_checkpoints", None)
        if (getattr(tracker, "role", None) == str(self.role)
                and getattr(tracker, "space", None) == 100101 and not tracker.stale):
            return tracker

    def hand_off(self, incoming):
        # Only transfer a confirmed change made during this particular load.
        # Never copy the live pose, pending observation or previous input counter.
        if incoming is None or incoming.checkpoint_at_load is None:
            return
        source, target = self.checkpoint(), incoming.checkpoint()
        if (source and target and source.profile is target.profile
                and tuple(target.last) == incoming.checkpoint_at_load
                and source.last != target.last):
            if not incoming.buffered:
                incoming.position = tuple(source.last)
            target.last = list(source.last)
            target.next_save = source.next_save


class Haven:
    """One shared map per local emulator, confined to its event loop."""

    def __init__(self, space, clock):
        self.space = space
        self.clock = clock
        self.members = {}
        self.pending = {}
        self._active = ()

    @staticmethod
    def appearance(props):
        # Only project visible character data, never arbitrary local experiment fields.
        return {k: props[k] for k in _APPEARANCE_KEYS if k in props}

    def teleport(self, player, args):
        if (player.haven is not self or getattr(player, "_haven_retired", False)
                or not player._haven_avatar or not isinstance(args, (tuple, list)) or len(args) < 3):
            return args
        eid, props = player._haven_avatar
        yaw = args[3] if len(args) > 3 else 0.
        direction = (yaw if type(yaw) in _NUM and abs(yaw) <= _MAX_FLOAT32 else 0., 0., 0.)
        pos = _valid_pos(args[2]) if args[0] == 100101 else None
        if args[0] == 100101 and pos is None:
            return args
        current = player.haven_member
        if (current and current.ready and args[0] == 100101 and args[1] == self.space
                and current.eid == eid and current.role == props["uid"]):
            # A reposition keeps the same visit. Keep both views until arrival.
            current.reposition = (pos, direction)
            return args
        if current:
            self.leave(player, clear_view=True)
            if player.haven_member is not None:
                return args
            player._haven_avatar = (eid, props)
            player._haven_retired = False
        if args[0] != 100101:
            return args
        m = Member(player, props["uid"], eid, player.guids[eid],
                   self.appearance(props), pos, self.clock() & _U32)
        if getattr(player, "space_id", None) == args[1] and getattr(player, "spaceno", None) == args[0]:
            # enter_space cleared the old population. The shared identifier alone
            # cannot tell that fresh visit from an in-place reposition.
            if args[1] != self.space and getattr(player, "filled", None) == self.space:
                player.filled = None
            player.space_id = self.space
        m.direction = direction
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
        active = self.members.get(m.role)
        if active and (tracker := active.checkpoint()):
            m.checkpoint_at_load = tuple(tracker.last)
        player.haven_member = self.pending[m.role] = m
        return (args[0], self.space, *args[2:])

    def ready(self, player, eid):
        m = player.haven_member
        if m is None or m.eid != eid or player.haven is not self:
            return
        if m.world is not None and (player.space is not m.world or not m.world.loaded):
            return
        if m.ready:
            if m.reposition is not None:
                m.position, m.direction = m.reposition
                m.reposition = None
                self._notify(m)
            return
        if self.pending.get(m.role) is not m:
            return
        old = self.members.get(m.role)
        if old:
            self.leave(old.player, clear_view=True)
            # Departure notifications can cancel or supersede this load.
            if self.pending.get(m.role) is not m:
                return
        del self.pending[m.role]
        m.ready = True
        others = self._active
        self.members[m.role] = m
        self._active = (*others, m)
        for peer in others:
            if player.haven_member is not m:
                return
            if peer.player.haven_member is peer:
                m.show(peer, self.space)
                if player.haven_member is m and peer.player.haven_member is peer:
                    peer.show(m, self.space)

    def leave(self, player, *, clear_view=False):
        if player.haven is not self:
            return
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
        m.hand_off(self.pending.get(m.role))
        del self.members[m.role]
        self._active = tuple(self.members.values())
        for peer in self._active:
            if peer.player.haven_member is peer:
                peer.hide(m)
        if clear_view:
            # An earlier callback may already have removed a peer from the roster.
            for peer in tuple(m.visible.values()):
                m.hide(peer)
        else:
            m.visible.clear()

    def observe(self, member, position, stamp=None, direction=()):
        """Use the entry handle that accepted the sample. True permits normal gameplay updates."""
        if member is None or member.player.haven_member is not member or member.reposition is not None:
            return False
        role = member.role
        if member.ready:
            if self.members.get(role) is not member:
                return False
        elif self.pending.get(role) is not member:
            return False
        if stamp is not None:
            if type(stamp) is not int or not 0 <= stamp <= _U32:
                return False
            last = member.last_stamp
            if last is not None and not 0 < ((stamp - last) & _U32) < _HALF_U32:
                return False
        if not isinstance(position, (tuple, list)) or len(position) != 3:
            return False
        x, y, z = position
        if not (type(x) in _NUM and abs(x) <= _MAX_COORD
                and type(y) in _NUM and abs(y) <= _MAX_COORD
                and type(z) in _NUM and abs(z) <= _MAX_COORD):
            return False
        if direction and isinstance(direction, (tuple, list)):
            n = len(direction)
            if n <= 3:
                for v in direction:
                    if type(v) not in _NUM or not abs(v) <= _MAX_FLOAT32:
                        break
                else:
                    member.direction = tuple(direction) + member.direction[n:]
        if stamp is not None:
            member.last_stamp = stamp
        member.position = (x, y, z)
        if not member.ready:
            # A provisional local pose may be displayed on entry. It cannot save progress.
            member.buffered = True
            return False
        return self._notify(member)

    def _notify(self, member):
        now = self.clock() & _U32
        stamp = member.stamp
        member.stamp = now if 0 < ((now - stamp) & _U32) < _HALF_U32 else (stamp + 1) & _U32
        role = member.role
        owner = member.player
        for peer in self._active:
            if peer is not member and peer.player.haven_member is peer and peer.visible.get(role) is member:
                peer.player.move_peer(member)
                if owner.haven_member is not member:
                    return False
        return True
