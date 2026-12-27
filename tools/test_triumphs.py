"""The Triumphs (server/triumphs.py) without the game: python -I tools/test_triumphs.py [folder with the tables]"""
import collections
import json
import os
import sys
import types

sys.path.append(os.path.dirname(os.path.abspath(__file__)))  # last: tools/dis.py is not the dis of Python
from simfight import check, done, gate, session

import combat
import triumphs

if not triumphs.table():
    sys.exit("AchievementData is missing: run tools/gamedata.py again.")
ROW, WANT = triumphs.triumphs(), triumphs.handbook.wanted
PLAIN = next(n for n, row in ROW.items() if WANT(n).get("listenEvent") == "DeleteItem" and row.get("careerID"))
SEAL = next(s for s, row in triumphs.seals().items() if row.get("gildedBadge") in triumphs.seals() and "seasonID" not in row and "expired" not in row)
GILD = triumphs.seals()[SEAL]["gildedBadge"]


def player(**avatar):
    """Somebody whose client writes down what it is told (sent), and how its lists and maps look afterwards (seen)."""
    who = session()
    who.avatar.update(teamLevel=1, **avatar)
    who.sent, who.given = [], []
    who.entity_call = lambda name, *args, **kw: who.sent.append((name, *args))
    who.set_props = lambda eid, props: who.seen.update(props)

    def set_attr(eid, path, value, oper=None):
        if path[0].startswith("Achievement_"):
            who.seen[path[0]].pop(path[1], None)
            if value is not None:
                who.seen[path[0]][path[1]] = value
    who.set_attr = set_attr
    who.list_append = lambda eid, name, value: who.seen.setdefault(name, []).append(value)
    who.list_pop = lambda eid, name, index: who.seen[name].pop(index)
    who.rewards.give = lambda *rewards, **more: who.given.append((rewards, more))
    who.seen = who.triumphs.props()
    return who


def same(name, got, want):
    if got != want:
        print(f"  {name}: {got!r}, not {want!r}")
    check(name, got == want, True)


def written(who, act):
    """Everything that is written to the file during act(): what a server that stops then would find."""
    found, patched = [], gate.DB.save
    del gate.DB.save  # the real one (simfight has put it away)
    gate.DB.write = lambda: found.append(json.loads(json.dumps(who.avatar)))
    try:
        act()
    finally:
        gate.DB.save = patched
        del gate.DB.write
    return found


def paying(who):
    """A reward that saves in the middle, as team XP and others do."""
    def give(*rewards, **more):
        who.avatar["bag"] = who.avatar.get("bag", 0) + 1
        gate.DB.save()
    return give


def alike(who):
    """What the client has is what a new login would say."""
    before = {name: value for name, value in who.seen.items() if name.startswith("Achievement_")}
    same("client and server agree", before, who.triumphs.props())


# ---- the tables ----
same("every Triumph says what it waits for", [n for n in ROW if not WANT(n)], [])
same("every Triumph has a reward", [n for n, row in ROW.items() if not triumphs.rewards.entry("RewardDetail", row["finishReward"])], [])
same("so have the points", [p for p, reward in triumphs.steps().items() if not triumphs.rewards.entry("RewardDetail", reward)], [])

# ---- counting ----
me = player()
want = WANT(PLAIN)
item, goal = want["condition"]["itemID"], want["targetValue"]
same("nothing yet", me.seen["Achievement_listenAchiData"][PLAIN], 0)
me.season.happened("DeleteItem", goal - 1, itemID=item)
same("counted by the number", me.seen["Achievement_listenAchiData"][PLAIN], goal - 1)
me.season.happened("DeleteItem", 5, itemID=item + 1)
same("another item does not count", me.seen["Achievement_listenAchiData"][PLAIN], goal - 1)
me.triumphs.claim(PLAIN)
same("no reward yet", me.given, [])
me.season.happened("DeleteItem", 5, itemID=item)
same("finished", (PLAIN in me.seen["Achievement_finishAchiData"], PLAIN in me.seen["Achievement_listenAchiData"]), (True, False))
same("its reward waits", me.seen["Achievement_needReceiveRewardAchi"], [PLAIN])
same("its points", me.seen["Achievement_careerAchiNum"], ROW[PLAIN]["achiNum"])
alike(me)
me.cs_Achievement__ReceiveAchievementReward(b"", [PLAIN, PLAIN, 1])
me.cs_Achievement__ReceiveAchievementReward(b"", [PLAIN])
same("claimed once", me.given, [((ROW[PLAIN]["finishReward"],), {})])
same("nothing waits", me.seen["Achievement_needReceiveRewardAchi"], [])
me.season.happened("DeleteItem", 5, itemID=item)
same("finished once", me.seen["Achievement_needReceiveRewardAchi"], [])
alike(me)

# ---- in a row, and parts that are worth more ----
streak, again = next((n, {worth: part for part, worth in triumphs.parts(n).items()}) for n in ROW
                     if triumphs.parts(n) and WANT(n)["targetValue"] == 7 and "pvpResult" in str([WANT(p) for p in triumphs.parts(n)]))
win, defeat = (WANT(again[worth])["condition"] for worth in (1, min(again)))
me = player()
for _ in range(6):
    me.triumphs.happened("GamePlaySucceed", **win)
same("six wins", me.triumphs.count(streak), 6)
me.triumphs.happened("GamePlaySucceed", **defeat)
same("a defeat", (me.triumphs.count(streak), me.seen["Achievement_listenAchiData"][streak]), (0, 0))
for _ in range(7):
    me.triumphs.happened("GamePlaySucceed", **win)
same("seven wins", str(streak) in me.triumphs.state()["done"], True)
heavy = next(n for n in ROW if max(triumphs.parts(n).values(), default=0) > 1)
part, worth = max(triumphs.parts(heavy).items(), key=lambda one: one[1])
me.triumphs.state()["counts"][str(part)] = 2
same("a part that is worth more", me.triumphs.count(heavy), 2 * worth)

# ---- an old save: finished with the login, without messages ----
level = max(WANT(n)["targetValue"] for n in ROW if WANT(n).get("listenEvent") == "TeamLevelChange")
old = session()
old.avatar["teamLevel"] = level
for name in ("entity_call", "set_props", "set_attr", "list_append", "list_pop"):
    setattr(old, name, lambda *args, **kw: check("no message before the login is over", 1, 0))
props = old.triumphs.props()
levels = [n for n in ROW if WANT(n).get("listenEvent") == "TeamLevelChange"]
same("the team levels", {*levels} <= {*props["Achievement_finishAchiData"]}, True)

# ---- Seals ----
me = player()
parts, gild = triumphs.parts_of(SEAL), triumphs.parts_of(GILD)
same("gilding comes later", {*gild} & {*me.seen["Achievement_listenAchiData"]}, set())
for number in parts:
    if "subTargets" in WANT(number):
        for part in WANT(number)["subTargets"]:
            me.triumphs.state()["counts"][str(part)] = 10 ** 9
    me.triumphs.state()["counts"][str(number)] = 10 ** 9
    me.triumphs.state()["seen"][str(number)] = [*range(100)]
me.triumphs.check()
same("all parts are finished", {*parts} <= {*me.seen["Achievement_finishAchiData"]}, True)
me.triumphs.claim(*parts[:-1])
same("no Seal yet", me.triumphs.state()["seals"], [])
me.triumphs.claim(parts[-1])
same("the Seal", [call for call in me.sent if call[0].startswith("Achievement")], [("Achievement.BitsetAutoSyncFunc", "finishBadgeData", SEAL, True)])
same("its title", me.given[-1][1], {"Achievement": {(triumphs.seals()[SEAL]["titleItem"], None): 1}})
same("now he can gild it", {*gild} <= {*me.seen["Achievement_listenAchiData"], *me.seen["Achievement_finishAchiData"]}, True)
alike(me)
me.sent.clear()
me.cs_Achievement__GetSeasonBadgeFinishNum(b"", SEAL)
same("how many have it", me.sent, [("Achievement.GetSeasonBadgeFinishNumCB", SEAL, 1, 1)])
me.triumphs.bits = False
me.sent.clear()
me.triumphs.arrive()
me.triumphs.arrive()
same("told again after a login, once", len(me.sent), 1)
same("on the name card", me.triumphs.points(), me.seen["Achievement_careerAchiNum"])
over = [n for n, row in ROW.items() if triumphs.seals().get(row.get("badgeID"), {}).get("seasonID", gate.SEASON) != gate.SEASON]
same("Seals of other seasons are closed", {*over} & {*me.triumphs.open()}, set())

# ---- points ----
me = player()
first = min(triumphs.steps())
with_points = [n for n, row in ROW.items() if row.get("achiNum")]
for number in with_points:
    if me.triumphs.points() < first:
        me.triumphs.state()["counts"][str(number)] = 10 ** 9
        me.triumphs.check()
same("the first reward for points waits", me.seen["Achievement_needReceiveRewardAchiNum"], [first])
alike(me)
me.given.clear()
me.cs_Achievement__ReceiveAchiNumReward(b"", first + 1)
me.cs_Achievement__ReceiveAchiNumReward(b"", first)
me.cs_Achievement__ReceiveAchiNumReward(b"", first)
same("paid once", me.given, [((triumphs.steps()[first],), {})])
alike(me)

# ---- following ----
me.cs_Achievement__TrackAchievement(b"", PLAIN, True)
me.cs_Achievement__TrackAchievement(b"", PLAIN, True)
same("followed", me.seen["Achievement_trackingAchis"], [PLAIN])
me.cs_Achievement__TrackAchievement(b"", PLAIN, False)
me.cs_Achievement__TrackAchievement(b"", PLAIN, False)
same("not any more", me.seen["Achievement_trackingAchis"], [])


# ---- what the rest of the server says ----
def moved(who, act):
    """The targets that something counts for."""
    before = dict(who.triumphs.state()["counts"])
    act()
    return {int(n) for n, count in who.triumphs.state()["counts"].items() if count != before.get(n)}


me = player()
box = next(n for n in ROW if (WANT(n).get("condition") or {}).get("source") == "Butterfly" and WANT(n)["condition"].get("spaceNo") == 100101)
butterfly = next(name for name, rows in combat.table("RewardDetail").items()
                 if any(isinstance(row, dict) and row.get("source") == "Butterfly" for row in rows.values()))
me.spaceno = 100101
same("a butterfly in Haven", box in moved(me, lambda: me.triumphs.rewarded(butterfly)), True)
me.spaceno = 100201
same("a butterfly elsewhere", box in moved(me, lambda: me.triumphs.rewarded(butterfly)), False)
# ---- when giving fails, nothing is ticked off ----
def fails(*rewards, **more):
    raise OSError


def tried(work):
    try:
        work()
    except OSError:
        return True


other = player()
other.triumphs.happened("DeleteItem", WANT(PLAIN)["targetValue"], itemID=WANT(PLAIN)["condition"]["itemID"])
other.triumphs.check()
other.rewards.give = fails
same("the reward fails", (tried(lambda: other.triumphs.claim(PLAIN)), other.triumphs.state()["ready"]), (True, [PLAIN]))
for number in ROW:
    other.triumphs.state()["done"].setdefault(str(number), 1)
point = other.triumphs.points_ready()[0]
same("that of the points", (tried(lambda: other.triumphs.claim_points(point)), other.triumphs.state()["paid"]), (True, []))
same("no target waits twice", [event for event, waiting in triumphs.listening().items() if len(waiting) != len({*waiting})], [])

del me.rewards.give
weapon = next(int(n) for n, row in combat.table("ItemData").items() if triumphs.rewards.items().get(int(n), [None])[0] == "weaponKinetic")
heard = []
me.triumphs.received = lambda *what: heard.append(what)
me.avatar["acquired"] = [weapon]
me.rewards.archived.clear()
me.rewards.arrive()
same("an old weapon is not received again at the login", heard, [])
del me.triumphs.received
same("give tells", bool(moved(me, lambda: me.rewards.give(butterfly))), True)

prefabs = combat.table("BasePrefab/MonsterPrefab")
fallen = next(name for name, row in prefabs.items() if row.get("Property", {}).get("race") == "Fallen")
hunt = {n for n in ROW if WANT(n).get("condition") == {"destID": 1002, "monsterType": "Fallen"}}
same("a Fallen in Jiangshi", hunt and hunt <= moved(me, lambda: me.triumphs.killed(types.SimpleNamespace(prefab_id=fallen), False)), True)
me.spaceno = 100301
same("a Fallen in the Red Sea Rift", hunt & moved(me, lambda: me.triumphs.killed(types.SimpleNamespace(prefab_id=fallen), False)), set())
same("ranks have the names of the table", {"Shinka"} <= {row.get("Property", {}).get("rank") for row in prefabs.values()}, True)

quick = next(n for n in ROW if {*(WANT(n).get("condition") or {})} == {"gamePlayType", "gamePlayDifficulty", "totalTime"})
c = WANT(quick)["condition"]
play = next(int(n) for n, row in combat.table("ActivityRuleData").items()
            if (row.get("gameplayType"), row.get("difficulty")) == (c["gamePlayType"], c["gamePlayDifficulty"]))
same("too slow", quick in moved(me, lambda: me.season.won(play, c["totalTime"] + 1)), False)
same("fast enough", quick in moved(me, lambda: me.season.won(play, c["totalTime"])), True)
calm = {n for n in ROW if "selfDeadNum" in (WANT(n).get("condition") or {}) or "allDeadNum" in (WANT(n).get("condition") or {})}
same("nobody said whether he died", calm & moved(me, lambda: me.season.won(play, 1.0)), set())

# ---- what the server can count today: written down in docs/triumphs.md ----
events = collections.Counter(WANT(n).get("listenEvent") for n in ROW)
print(len(ROW), "Triumphs,", len(triumphs.seals()), "Seals,", len(events), "events")

# ---- the server may stop at any moment ----
other.seen = other.triumphs.props()
for what, claim, had in ((PLAIN, other.triumphs.claim, lambda one: PLAIN not in one["ready"]),
                         (point, other.triumphs.claim_points, lambda one: point in one["paid"])):
    other.avatar["bag"], other.rewards.give = 0, paying(other)
    saves = written(other, lambda: claim(what))
    same("the reward and that he has had it", [(one["bag"], had(one["triumphs"])) for one in saves], [(1, True)])
done()
