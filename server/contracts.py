"""The quests of Shifting Gates (docs/shifting_gates.md; in the client "TroveContract"). A beacon stands in the sector. Whoever starts it has to
shoot a few spheres, to find a chest or to hold a point, and gets Data for it.

The names in the level scripts say how they go on: on the right and on the left side of a sector there are four each, "右1" to "右4" and "左1" to
"左4", so one on each side at a time, in this order. The two golden ones of a sector have no number."""
import functools
import json
import math
import os
import random
import re
import time

import combat
import missions
import strikes

LEVEL = {"A": "S2_Trove_area_3", "B": "S2_Trove_area_1", "C": "S2_Trove_area_2"}  # sector -> its level script
NAME = re.compile(r"^(?:(?P<side>[右左])(?P<turn>\d))?.*?(?P<gold>金?)色?(?P<kind>打?球|宝箱|占点)"
                  r"-?(?P<gold2>金?)(?P<number>\d*)[-（(]*(?P<what>.*)$")
KINDS = {"球": "spheres", "打球": "spheres", "宝箱": "chest", "占点": "point"}
START, OPEN = 1016, 61  # InteractData: that of a quest ("Trove合约"), and of a chest
DONE = "ts01122"  # MessageData: "Quest complete. Data rewards dropped!"
BEACON, SCAN, OPENING = "e31311", "e31312", "e31319"  # effects: it stands there, twice, and somebody has started it
AGAIN, GOLDEN = 15.0, 240.0  # seconds until the next one on the same side, and before the first golden one; ours
HOLD, RADIUS = 12.0, 5.5  # seconds to hold a point (ours), and how near one has to be (effectRadius)
GUARDS = 0.1, 3  # the level script calls the group at a point "10%干扰怪"; how many there are is ours
OCCUPYING, NOBODY, FINISHED = 1, 0, 4  # UConst.OccupyStatus
READY, BROKEN = 0, 3  # Status_state of a sphere
NOTHING, APPEARED = "s3127", 2  # a model without anything to see: the look of a sphere is an effect; BornStatus_bornState of a chest
STAYS = 4.0  # seconds that an open chest and what is left of a sphere stay there
SPHERE = ("shapeType", "shapeArgs", "scaleVec3", "configureRBData", "customDestroyEffect", "destroyWhenBroken", "ignoredByMonster", "canBeExplode")
POINT = ("charid", "effectRadius", "imgIcon", "needOpenUI", "prgStyle", "shapeLayer")


@functools.lru_cache(None)
def script(sector):
    """{key: thing}"""
    try:
        with open(os.path.join(missions.LEVELS, LEVEL[sector] + ".json"), encoding="utf-8") as f:
            return {key: {**thing, "script": LEVEL[sector]} for key, thing in json.load(f)["Entities"].items()}
    except OSError:
        return {}


@functools.lru_cache(None)
def quests(sector):
    """{side: [quest, in their order]}, the golden ones under "金". A quest: {"kind", "start", "icon", "effects", "drops", "parts", "guards"},
    with the keys of its things; drops: how much Data lies where.
    Things belong together that have the same kind and number, except for the icon and the effects, whose names have slips: they are those at
    the same spot."""
    things, found, order = script(sector), {}, {}
    for key, thing in things.items():
        name = NAME.match(thing["Edit"].get("editName") or "")
        if name:
            gold = bool(name["gold"] or name["gold2"] or "金" in name["what"][:2])
            one = found.setdefault((name["kind"][-1], gold, "" if gold else name["number"]), [])
            if thing["Type"] == "EmptyEntity":
                order[name["side"] or "金", int(name["turn"] or 0), name["kind"][-1]] = one, KINDS[name["kind"]]
            else:
                one.append(key)
    sides = {}
    for (side, _, _), (keys, kind) in sorted(order.items(), key=lambda entry: entry[0]):
        by = {}
        for key in keys:
            by.setdefault(things[key]["Type"], []).append(key)
        if "InteractEntity" in by:
            start = missions.place(things[by["InteractEntity"][0]])
            near = {thing["Property"].get("sceneEffectIDStr", "icon"): key for key, thing in things.items()
                    if thing["Type"] in ("SceneEffect", "TroveGuidePointEntity") and math.dist(missions.place(thing), start) < 3.0}
            drops = {key: int(worth[1]) for key in by.get("ItemDropEntity", ())
                     if (worth := re.search(r"掉落块(?:\d-)?(\d+)$", things[key]["Edit"]["editName"]))}
            sides.setdefault(side, []).append({
                "kind": kind, "start": by["InteractEntity"][0], "icon": near.pop("icon"), "effects": near, "drops": drops,
                "parts": by.get({"spheres": "Destructible", "chest": "TreasureBoxBase", "point": "OccupyPointPVE"}[kind], []),
                "guards": by.get("BatchSpawn", [])})
    return sides


def empty(known):
    """The properties of a point that nobody has. known: those of the level script."""
    return {"statusCode": NOBODY, "entityIDList": [], "CProgress_point": 0.0, "CProgress_minPoint": 0.0, "CProgress_maxPoint": 100.0,
            "CProgress_rate": 0.0, **{name: known[name] for name in POINT if known.get(name) not in (None, "")}}


class Point:
    """A point that the player has to hold for a while (OccupyPointPVE). What he has does not get less when he leaves."""
    def __init__(self, trove, eid, spot, seconds):
        self.trove, self.session, self.eid, self.spot, self.seconds = trove, trove.session, eid, spot, seconds
        self.held, self.since = 0.0, None  # seconds before; when he has come

    def tick(self, now):
        """Whether he has it now."""
        inside = not self.session.combat.dead and self.trove.near(self.spot, RADIUS)
        full = self.since is not None and self.held + now - self.since >= self.seconds
        if self.since is not None and (full or not inside):
            self.held, self.since = self.held + now - self.since, None
            self.session.list_pop(self.eid, "entityIDList", 0)
            self.session.set_props(self.eid, {"statusCode": FINISHED if full else NOBODY, "CProgress_rate": 0.0,
                                              "CProgress_point": min(100.0, 100.0 * self.held / self.seconds)})
        elif inside and self.since is None:
            self.since = now
            # In this order: the client shows how far he is when the status says that he is among those
            self.session.list_append(self.eid, "entityIDList", self.session.avatar_id.decode())
            for props in ({"CProgress_refreshTime": time.time(), "CProgress_point": 100.0 * self.held / self.seconds},
                          {"CProgress_rate": 100.0 / self.seconds}, {"statusCode": OCCUPYING}):
                self.session.set_props(self.eid, props)
        return full


class Quests:
    """Those of a match. trove: the match (trove.Trove)."""
    def __init__(self, trove):
        self.trove, self.session = trove, trove.session
        self.turns = {}  # (sector, side) -> how many he has done there
        self.now = {}  # side -> what is there: a Quest
        self.next = {}  # side -> when there is another one

    def clear(self):
        """He leaves the sector."""
        for one in self.now.values():
            one.remove()
        self.now, self.next = {}, {}

    def tick(self, now):
        sector = self.trove.sector
        for side, those in quests(sector).items():
            one = self.now.get(side)
            if one and one.tick(now):
                one.remove()
                del self.now[side]
                self.turns[sector, side] = self.turns.get((sector, side), 0) + 1
                self.next[side] = now + (GOLDEN if side == "金" else AGAIN)
            elif not one and now >= self.next.get(side, 0.0):
                if side != "金" or time.time() > self.trove.ends - GOLDEN:
                    self.now[side] = Quest(self.trove, sector, those[self.turns.get((sector, side), 0) % len(those)])

    @property
    def busy(self):
        """Whether he has begun one that is not done yet."""
        return any(one.begun and one.parts for one in self.now.values())

    def use(self, eid):
        for one in self.now.values():
            one.use(eid)

    def hit(self, eid):
        """Whether the player has hit a sphere."""
        return any(one.hit(eid) for one in self.now.values())


class Quest:
    def __init__(self, trove, sector, plan):
        self.trove, self.session, self.things, self.plan = trove, trove.session, script(sector), plan
        self.there = []  # entities
        self.parts = {}  # entity -> key: what is left to do
        self.drops = dict(plan["drops"])
        self.points = {}  # entity -> Point
        self.begun, self.over = False, None  # when the last part was done
        trove.mark(icons().get(plan["icon"]), True)
        self.beacon = [self.make(plan["start"], **strikes.usable(START, 0, None)), self.make(plan["icon"])]
        self.beacon += [self.make(plan["effects"][effect]) for effect in (BEACON, SCAN) if effect in plan["effects"]]

    def make(self, key, **props):
        eid = self.session.create_in_space(self.things[key]["Type"], {**missions.ids(self.things, key), **props}, missions.place(self.things[key]))
        self.there.append(eid)
        return eid

    def gone(self, eid):
        if eid in self.there:
            self.there.remove(eid)
            self.session.remove_entity(eid)

    def remove(self):
        self.trove.mark(icons().get(self.plan["icon"]), False)
        for eid in [*self.there]:
            self.gone(eid)

    def use(self, eid):
        if not self.begun and eid == self.beacon[0]:
            self.begin()
        elif self.plan["kind"] == "chest" and eid in self.parts and self.trove.near(self.spot(self.parts[eid]), 6.0):
            self.session.set_props(eid, {"Status_state": strikes.OPENED})
            self.finish(eid, self.parts.pop(eid))

    def begin(self):
        """He has started it."""
        self.begun = True
        self.trove.mark(icons().get(self.plan["icon"]), False)
        for eid in self.beacon:
            self.gone(eid)
        if OPENING in self.plan["effects"]:
            self.make(self.plan["effects"][OPENING])
        for key in self.plan["parts"]:
            known = self.things[key]["Property"]
            if self.plan["kind"] == "spheres":
                props = {"Status_state": READY, "charid": NOTHING, "maxhp": 100.0, "hp": 100.0, "camp": 3,
                         **{name: known[name] for name in SPHERE if name in known}}
            elif self.plan["kind"] == "chest":
                props = {"Status_state": strikes.CLOSED, "BornStatus_bornState": APPEARED, "charid": known["charid"], **strikes.usable(OPEN, 0, None)}
            else:
                props = empty(known)
            eid = self.make(key, **props)
            self.parts[eid] = key
            if self.plan["kind"] == "point":
                self.points[eid] = Point(self.trove, eid, self.spot(key), HOLD)
        if self.plan["guards"] and random.random() < GUARDS[0]:
            self.trove.guard(self.spot(self.plan["guards"][0]), GUARDS[1])

    def spot(self, key):
        return tuple(missions.place(self.things[key]))

    def hit(self, eid):
        if self.plan["kind"] != "spheres" or eid not in self.parts:
            return False
        self.session.set_props(eid, {"hp": 0.0, "Status_state": BROKEN})
        self.finish(eid, self.parts.pop(eid))
        return True

    def finish(self, eid, key):
        """One part is done. Data lies there when it was the last one; at the two points of a golden one at each."""
        spots = sorted(self.drops, key=lambda drop: math.dist(self.spot(drop), self.spot(key)))
        for drop in spots if not self.parts else spots[:1] if len(spots) > 1 else ():
            self.trove.drop(self.drops.pop(drop) * (2 if self.trove.double else 1), self.spot(drop))
        if not self.parts:
            self.session.entity_call("ShowTipsByMessageID", DONE, eid=self.session.avatar_id)

    def tick(self, now):
        """Whether it is over."""
        for eid, point in self.points.items():
            if eid in self.parts and point.tick(now):
                self.finish(eid, self.parts.pop(eid))
        if self.begun and not self.parts:
            self.over = self.over or now
        return self.over is not None and now > self.over + STAYS


@functools.lru_cache(None)
def icons():
    """{key of a point of the level scripts: key of its icon}"""
    return {icon["onlyKey"].rsplit("_", 1)[-1]: key for key, icon in combat.table("Ets2Data/TroveMapIconData").items() if icon.get("contractType")}
