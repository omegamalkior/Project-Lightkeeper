"""Host-side bridge between a damage actor and the offline team match.

Inputs are already validated by the calling combat system. Never accept damage
amounts, shooter identities or timestamps directly from a participant.
"""

from copy import deepcopy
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
        self._hits = set()
        self._result = None

    def advance(self, tick):
        before = {name: p.returns for name, p in self.match.players.items()}
        if not self.match.advance(tick):
            return False
        for name, p in self.match.players.items():
            if p.returns > before[name]:
                actor = self.actors[name]
                actor.hp, actor.shield = self._initial[name]
        self._capture()
        return True

    def hit(self, event, source, target, amount):
        """Apply a distinct host hit once. Only a lethal transition earns credit."""
        m = self.match
        if m.phase != "active" or not isinstance(event, str) or not event or event in self._hits:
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
        if victim.hp <= 0 and not m.credit(event, source, target):
            victim.hp, victim.shield = before
            return False
        self._hits.add(event)
        self._capture()
        return True

    def _capture(self):
        if self._result is None and self.match.phase in ("finished", "tie_unresolved"):
            self._result = self.match.snapshot()
            self._hits.clear()

    def result(self):
        """A detached final scoreboard, still available after the last departure."""
        return deepcopy(self._result)

    def standing(self, name):
        """Participant perspective. Do not choose a tie policy for an unresolved clock."""
        if self._result is None or name not in self._result["players"]:
            return None
        team = self._result["players"][name]["team"]
        winner = self._result["winner"]
        outcome = "unresolved" if winner is None else ("win" if team == winner else "loss")
        return {"team": team, "outcome": outcome, "score": self._result["score"].copy()}
