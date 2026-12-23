"""Check synthetic team results using the existing server codec.

Run with python -I tools/check_team_results.py from the repository root.
This is a test-only data shape, independent of any client message schema.
No server launch, files, account, or network required.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import mpack


def round_trip(value):
    decoded = mpack.unpack(mpack.pack(value))
    if decoded != value:
        raise ValueError("codec changed the test record")
    return decoded


def score_matches(actual, expected):
    # Equality alone accepts booleans and floats as integer counters.
    return actual == expected and all(type(n) is int for n in actual.values())


def check_final(final, scores, clock, reason, teams, stats):
    required = {"score", "winner", "time", "reason", "players"}
    if not isinstance(final, dict) or not required.issubset(final):
        raise ValueError("incomplete result")
    winner = None if scores["Red"] == scores["Blue"] else max(scores, key=scores.get)
    phase = "tie_unresolved" if winner is None else "finished"
    if reason not in ("target", "timeout") or (reason == "target" and winner is None):
        raise ValueError("invalid finish reason")
    if (not score_matches(final["score"], scores) or winner != final["winner"]
            or type(final["time"]) is not int or clock != final["time"]
            or final["reason"] != reason or final.get("phase", phase) != phase
            or not isinstance(final["players"], dict) or set(final["players"]) != set(teams)):
        raise ValueError("result mismatch")
    for p, row in final["players"].items():
        if not isinstance(row, dict) or row.get("team") != teams[p] or row.get("ready_at") is not None:
            raise ValueError("row mismatch")
        counts = [row.get(k) for k in ("kills", "deaths", "returns")]
        if not all(type(n) is int for n in counts) or counts != stats[p]:
            raise ValueError("row mismatch")


def verify(events, result):
    """Recount the fixture using only decoded events, then compare all rows."""
    if isinstance(events, (str, bytes, dict)):
        raise ValueError("invalid events")
    teams, stats, down = {}, {}, set()
    seen, departed = set(), set()
    scores = {"Red": 0, "Blue": 0}
    phase, clock = "lobby", 0
    for source in events:
        e = round_trip(source)
        if not isinstance(e, dict):
            raise ValueError("invalid event")
        if type(e.get("time")) is not int:
            raise ValueError("invalid tick")
        if e["time"] < clock:
            raise ValueError("clock reversal")
        clock = e["time"]
        kind = e.get("event")
        if phase == "lobby" and kind == "joined":
            players = e.get("players")
            team = e.get("team")
            if not isinstance(players, list) or type(team) is not str or team not in scores:
                raise ValueError("invalid roster")
            for player in players:
                if type(player) is not str or not player or player in teams:
                    raise ValueError("invalid roster")
                teams[player] = team
                stats[player] = [0, 0, 0]
        elif phase == "lobby" and kind == "start":
            if any(sum(t == team for t in teams.values()) != 6 for team in scores):
                raise ValueError("incomplete roster")
            phase = "active"
        elif phase == "active" and kind == "defeat":
            eid = e.get("id")
            a, b = e.get("attacker"), e.get("victim")
            if (type(eid) is not str or not eid or eid in seen
                    or type(a) is not str or type(b) is not str
                    or a not in teams or b not in teams
                    or a in down or b in down or teams[a] == teams[b]):
                raise ValueError("invalid credit")
            seen.add(eid)
            down.add(b)
            stats[a][0] += 1
            stats[b][1] += 1
            scores[teams[a]] += 1  # Fixture convention only.
            if not score_matches(e.get("score"), scores):
                raise ValueError("score mismatch")
        elif phase == "active" and kind == "return":
            p = e.get("player")
            if type(p) is not str or p not in down:
                raise ValueError("unexpected return")
            down.remove(p)
            stats[p][2] += 1
        elif phase == "active" and kind == "stop":
            check_final(round_trip(result), scores, clock, e.get("reason"), teams, stats)
            phase = "finished"
        elif phase == "finished" and kind == "exit":
            p = e.get("player")
            if type(p) is not str or p not in teams or p in departed:
                raise ValueError("invalid exit")
            departed.add(p)
        else:
            raise ValueError("unexpected event")
    if phase != "finished" or departed != set(teams):
        raise ValueError("incomplete lifecycle")
    return scores


def sample():
    events, rows = [], {}
    for team in ("Red", "Blue"):
        names = [team + str(i) for i in range(6)]
        events.append(dict(event="joined", time=0, team=team, players=names))
        for p in names:
            rows[p] = dict(team=team, kills=0, deaths=0, returns=0)
    scores = {"Red": 1, "Blue": 0}
    events.extend([
        dict(event="start", time=0),
        dict(event="defeat", time=1, id="d", attacker="Red0", victim="Blue0", score=scores.copy()),
        dict(event="return", time=3, player="Blue0"),
        dict(event="stop", time=4, reason="timeout"),
    ])
    rows["Red0"]["kills"] = 1
    rows["Blue0"].update(deaths=1, returns=1)
    events.extend(dict(event="exit", time=4, player=p) for p in rows)
    return events, dict(time=4, score=scores, players=rows, reason="timeout", winner="Red")


class ResultsTest(unittest.TestCase):
    def test_complete(self):
        self.assertEqual(verify(*sample()), {"Red": 1, "Blue": 0})

    def test_duplicate_credit_after_return(self):
        events, result = sample()
        events.insert(5, dict(events[3], time=3))
        with self.assertRaisesRegex(ValueError, "invalid credit"):
            verify(events, result)

    def test_wrong_player_total(self):
        events, result = sample()
        result["players"]["Blue0"]["returns"] = 0
        with self.assertRaisesRegex(ValueError, "row mismatch"):
            verify(events, result)

    def test_late_return(self):
        events, result = sample()
        events.insert(6, dict(events[4], time=4))
        with self.assertRaisesRegex(ValueError, "unexpected event"):
            verify(events, result)

    def test_missing_exit(self):
        events, result = sample()
        with self.assertRaisesRegex(ValueError, "incomplete lifecycle"):
            verify(events[:-1], result)


if __name__ == "__main__":
    unittest.main()
