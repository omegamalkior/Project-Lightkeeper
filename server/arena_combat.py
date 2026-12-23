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
        self._returns = {}
        for name, actor in actors.items():
            hp, shield = actor.hp, actor.shield
            if type(hp) not in (int, float) or type(shield) not in (int, float):
                raise ValueError("invalid starting health")
            try:
                ok = isfinite(hp) and hp > 0 and isfinite(shield) and shield >= 0
            except OverflowError as exc:
                raise ValueError("invalid starting health") from exc
            if not ok:
                raise ValueError("invalid starting health")
            self._initial[name] = (hp, shield)
            self._returns[name] = match.players[name].returns

    def advance(self, tick):
        if not self.match.advance(tick):
            return False
        for name, p in self.match.players.items():
            if p.returns > self._returns[name]:
                self._returns[name] = p.returns
                actor = self.actors[name]
                actor.hp, actor.shield = self._initial[name]
        return True

    def hit(self, event, source, target, amount):
        """Apply a distinct host hit once. Only a lethal transition earns credit."""
        m = self.match
        if not m.accepts_event(event):
            return False
        if type(amount) not in (int, float) or amount <= 0:
            return False
        try:
            amount = float(amount)
        except OverflowError:
            return False
        if not isfinite(amount):
            return False
        if type(source) is not str or type(target) is not str:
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
