"""Host-side bridge between a damage actor and the offline team match.

Inputs are already validated by the calling combat system. Never accept damage
amounts, shooter identities or timestamps directly from a participant.
"""

from math import isfinite


class CombatBridge:
    """One bridge owns damage and clock progression for one started match."""

    def __init__(self, match, actors):
        if match.phase != "active" or set(actors) != set(match.players):
            raise ValueError("one actor per active slot required")
        if len({id(a) for a in actors.values()}) != len(actors):
            raise ValueError("actor shared by two slots")
        self.match = match
        self.actors = actors.copy()
        self._initial = {}
        for name, actor in actors.items():
            if not isfinite(actor.hp) or actor.hp <= 0 or not isfinite(actor.shield) or actor.shield < 0:
                raise ValueError("invalid starting health")
            self._initial[name] = (actor.hp, actor.shield)

    def advance(self, tick):
        before = {name: p.returns for name, p in self.match.players.items()}
        if not self.match.advance(tick):
            return False
        for name, p in self.match.players.items():
            if p.returns > before[name]:
                actor = self.actors[name]
                actor.hp, actor.shield = self._initial[name]
        return True

    def hit(self, event, source, target, amount):
        """Apply a distinct host hit once. Only a lethal transition earns credit."""
        m = self.match
        if not isinstance(event, str) or not m.accepts_event(event):
            return False
        if type(amount) not in (int, float) or amount <= 0:
            return False
        try:
            amount = float(amount)
        except OverflowError:
            return False
        if not isfinite(amount):
            return False
        a, b = m.players.get(source), m.players.get(target)
        if not a or not b or a.team == b.team or a.ready_at is not None or b.ready_at is not None:
            return False
        victim = self.actors[target]
        if self.actors[source].hp <= 0 or victim.hp <= 0:
            return False
        before = victim.hp, victim.shield
        victim.hurt(amount)
        accepted = m.credit(event, source, target) if victim.hp <= 0 else m.record_damage(event)
        if not accepted:
            victim.hp, victim.shield = before
            return False
        return True

    def result(self):
        return self.match.result()

    def standing(self, name):
        return self.match.standing(name)
