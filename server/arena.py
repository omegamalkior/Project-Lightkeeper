"""Single-use, in-memory team match. Only the host advances time or credits defeats."""

from dataclasses import dataclass


@dataclass
class Slot:
    team: str
    kills: int = 0
    deaths: int = 0
    returns: int = 0
    ready_at: int | None = None


class Arena:
    """A deterministic host for a generic two-team score race, in integer ticks."""

    def __init__(self, *, size, target, duration, delay, points):
        if any(type(n) is not int or n < 1 for n in (size, target, duration, delay, points)):
            raise ValueError("rules must be positive integers")
        self.size, self.target, self.duration = size, target, duration
        self.delay, self.points = delay, points
        self.phase = "lobby"
        self.time = 0
        self.players = {}
        self.score = {"Red": 0, "Blue": 0}
        self._events = set()
        self._down = set()
        self._final = None
        self._remaining = set()
        self.reason = self.winner = None

    def join(self, *party):
        if self.phase != "lobby" or not 1 <= len(party) <= self.size:
            return False
        if any(type(p) is not str or not p or p in self.players for p in party):
            return False
        if len(set(party)) != len(party):
            return False
        sizes = {t: sum(p.team == t for p in self.players.values()) for t in self.score}
        team = min(sizes, key=sizes.get)
        if sizes[team] + len(party) > self.size:
            return False
        self.players.update({name: Slot(team) for name in party})
        return True

    def start(self):
        if self.phase != "lobby" or len(self.players) != self.size * 2:
            return False
        self.phase = "active"
        self._remaining = set(self.players)
        return True

    def advance(self, tick):
        """Process returns before this tick's credits. Deadline wins exact ties."""
        if type(tick) is not int or tick < self.time:
            raise ValueError("invalid tick")
        if self.phase != "active":
            return False
        self.time = min(tick, self.duration)
        if self._down:
            returned = []
            for name in self._down:
                p = self.players[name]
                if p.ready_at <= self.time and p.ready_at < self.duration:
                    p.ready_at = None
                    p.returns += 1
                    returned.append(name)
            for name in returned:
                self._down.remove(name)
        if self.time == self.duration:
            self._finish("timeout")
        return True

    def accepts_event(self, event_id):
        """Damage and direct defeat credits share one ID space per match."""
        return (self.phase == "active" and type(event_id) is str
                and bool(event_id) and event_id not in self._events)

    def record_damage(self, event_id):
        """Remember an accepted nonlethal hit without changing the score."""
        if not self.accepts_event(event_id):
            return False
        self._events.add(event_id)
        return True

    def credit(self, event_id, attacker, victim):
        """Accept one host-validated defeat at the current tick."""
        if not self.accepts_event(event_id):
            return False
        if type(attacker) is not str or type(victim) is not str:
            return False
        a, b = self.players.get(attacker), self.players.get(victim)
        if not a or not b or a.team == b.team:
            return False
        if a.ready_at is not None or b.ready_at is not None:
            return False
        self._events.add(event_id)
        a.kills += 1
        b.deaths += 1
        b.ready_at = self.time + self.delay
        self._down.add(victim)
        self.score[a.team] += self.points
        if self.score[a.team] >= self.target:
            self._finish("target")
        return True

    def _finish(self, reason):
        self.reason = reason
        self.phase = "finished"
        if self.score["Red"] != self.score["Blue"]:
            self.winner = max(self.score, key=self.score.get)
        else:
            self.phase = "tie_unresolved"
        for name in self._down:
            self.players[name].ready_at = None
        self._down.clear()
        self._events.clear()
        # A host credit or timeout can end play outside CombatBridge. Freeze
        # once, before the last departure clears the live roster.
        self._final = self.snapshot()

    def result(self):
        """Return a detached scoreboard, including after the last exit."""
        final = self._final
        if final is None:
            return None
        # Scores and Slot fields are scalars. Copy the mutable containers once
        # per reader without recursively visiting each scalar for every seat.
        return {**final, "score": final["score"].copy(),
                "players": {name: row.copy() for name, row in final["players"].items()}}

    def standing(self, name):
        final = self._final
        if final is None or type(name) is not str or name not in final["players"]:
            return None
        team = final["players"][name]["team"]
        winner = final["winner"]
        outcome = "unresolved" if winner is None else ("win" if team == winner else "loss")
        return {"team": team, "outcome": outcome, "score": final["score"].copy()}

    def snapshot(self):
        return dict(phase=self.phase, time=self.time, score=self.score.copy(),
                    reason=self.reason, winner=self.winner,
                    players={name: vars(p).copy() for name, p in self.players.items()})

    def leave(self, name):
        if type(name) is not str:
            return False
        if self.phase == "lobby":
            return self.players.pop(name, None) is not None
        if self.phase not in ("finished", "tie_unresolved") or name not in self._remaining:
            return False
        self._remaining.remove(name)
        if not self._remaining:
            self.phase = "closed"
            self.players.clear()
        return True
