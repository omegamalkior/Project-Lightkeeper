"""In-process compatibility adapter for the fork's optional patrol module.

The host must supply accepted shot timing, damage and an authenticated slot
from its own combat state. No network method is registered by this module.
"""

from math import isfinite
from types import SimpleNamespace


class ContactRouter:
    def __init__(self, bridge, patrol):
        self.bridge = bridge
        self.patrol = patrol
        self.filters = {name: patrol.DirectHits() for name in bridge.actors}

    def resolve(self, shooter, record, *, damage):
        """Route an already authorized shot only if exactly one live actor fits."""
        if type(shooter) is not str:
            return False
        host = self.bridge
        match = host.match
        source = match.players.get(shooter)
        if match.phase != "active" or source is None or source.ready_at is not None:
            return False
        if host.actors[shooter].hp <= 0:
            return False
        if type(damage) not in (int, float) or damage <= 0:
            return False
        try:
            dmg = float(damage)
        except OverflowError:
            return False
        if not isfinite(dmg):
            return False
        check = self.filters[shooter]
        if not isinstance(record, dict) or not check.required.issubset(record):
            return False
        shooter_eid = shooter.encode()
        if record["attackerID"] not in (shooter, shooter_eid):
            return False
        uid = record["bulletuid"]
        if not isinstance(uid, (str, bytes)) or not 0 < len(uid) <= 128:
            return False
        try:
            uid = uid.encode() if isinstance(uid, str) else uid
            start = self.patrol.point(record["startPos"])
            direction = self.patrol.point(record["direction"])
            contact = self.patrol.point(record["harmPos"])
        except (ValueError, OverflowError, TypeError):
            return False
        target = None
        for name, actor in host.actors.items():
            if (name != shooter and actor.hp > 0 and match.players[name].ready_at is None
                    and check.intersects(start, direction, contact, actor.position)):
                if target is not None:
                    return False
                target = name
        if target is None or match.players[target].team == source.team:
            return False
        event = shooter_eid.hex() + ":" + uid.hex()
        if not match.accepts_event(event):
            return False
        world = SimpleNamespace(
            player=host.actors[shooter], enemy=host.actors[target], over=False,
            take_hit=lambda: host.hit(event, shooter, target, dmg),
        )
        return check.accept(record, shooter_eid, world)
