"""Zev leads the way in the first mission (docs/prologue.md, "Zev"): he flies along the paths of the level script, a few metres
ahead of the player, and waits when the player falls behind."""
import math

import enemies
import missions

FAST = 9.0  # metres a second: a little more than the player runs
AHEAD, AGAIN = 9.0, 8.0  # metres that he likes to be ahead of the player, and how near the player has to come when he waits
ASIDE = 4.0  # so far the player may be from the path before it counts as being behind
SLOW = 0.5  # he does not creep
LIGHT = "me20323"  # BaseModel, "M1 Ghost shining effect 2": the glow around him
PICKS_UP = 12.0  # metres a second, every second: he neither starts nor stops at once


def thing(dungeon, key):
    return missions.script(dungeon).get(key)


def path(dungeon, key):
    """The points of a path of the level script (MonsterAIPath), or none if it has not been saved."""
    found = thing(dungeon, key)
    return [tuple(node["Property"]["node"]) for node in found["Property"]["nodeList"]] if found else []


def identity(dungeon, position):
    """What the level script knows about him at this place, such as how he comes and goes: in splinters of light."""
    for key, found in missions.script(dungeon).items():
        if found["Type"] == "Npc" and found.get("PrefabID") == "NPC_Zev" and math.dist(found["Property"]["position"], position) < 1:
            known = missions.ids(missions.script(dungeon), key)
            return {name: known[name] for name in ("entityKey", "instanceID", "belongEtsName", "rotation")}
    return {}


def nearest(points, spot):
    """How far along the way the spot is, and how far beside it."""
    best, gone = (0.0, math.inf), 0.0
    for a, b in zip(points, points[1:]):
        length = math.dist(a, b) or 0.01
        share = min(max(sum((q - p) * (s - p) for p, q, s in zip(a, b, spot)) / length ** 2, 0.0), 1.0)
        beside = math.dist(spot, [p + (q - p) * share for p, q in zip(a, b)])
        if beside < best[1]:
            best = gone + share * length, beside
        gone += length
    return best


def along(points, gone):
    """The place so many metres along the way, and the direction there."""
    for a, b in zip(points, points[1:]):
        length = math.dist(a, b)
        if gone <= length:
            return [p + (q - p) * gone / (length or 1) for p, q in zip(a, b)], enemies.direction(a, b)
        gone -= length
    return list(points[-1]), enemies.direction(points[-2], points[-1])


class Zev:
    def __init__(self, session):
        self.session = session
        self.forget()

    def forget(self):
        """The player travels. The client drops him by itself."""
        self.eid, self.pos, self.points = None, None, []
        self.gone = self.reached = 0.0  # metres that he, and the player, have come on this way
        self.flies, self.speed = False, 0.0
        self.goes = False  # he hides himself when he is there

    def appear(self, position):
        """He is there now, and waits."""
        self.leave()
        self.pos = list(position)
        self.eid = self.session.create_person("NPC_Zev", self.pos, free=True, **{
            "npcNickName": "3757510135", **identity(self.session.mission, position)})

    def shine(self):
        """His model has no light of its own. The client does without an effect whose entity has no model yet."""
        self.session.entity_call("SFX.PlayEffectCharIDByServer", LIGHT, LIGHT, eid=self.eid)

    def leave(self):
        """He hides himself."""
        if self.eid in self.session.guids:
            self.session.remove_entity(self.eid)
        self.forget()

    def go(self):
        """He hides himself, but not before the end of his way."""
        if self.points:
            self.goes = True
        else:
            self.leave()

    def lead(self, points):
        """He flies along these points, from where he is now."""
        if len(points) < 2:
            return
        if not self.eid:
            self.appear(points[0])
        if math.dist(self.pos, points[0]) > 0.5:
            points = [tuple(self.pos), *points]
        self.points, self.gone, self.reached = list(points), 0.0, 0.0

    def tick(self, player, step):
        """Goes on for `step` seconds. Returns his PositionInfo if he has moved."""
        if not self.points or self.eid not in self.session.guids:
            return []
        length = sum(map(math.dist, self.points, self.points[1:]))
        reached, beside = nearest(self.points, player)
        self.reached = max(self.reached, reached)
        lead = self.gone - self.reached + max(beside - ASIDE, 0.0)
        speed = min(FAST, 2 * (AHEAD - lead), self.speed + PICKS_UP * step)
        if self.gone >= length or self.flies and speed < SLOW or not self.flies and lead > AGAIN:
            if self.flies:
                self.fly(False)
            if self.gone >= length:
                self.points = []
                if self.goes:
                    self.leave()
            return []
        if not self.flies:
            self.fly(True)
        self.speed = max(speed, SLOW)
        self.gone = min(self.gone + self.speed * step, length)
        self.pos, yaw = along(self.points, self.gone)
        return [enemies.position_info(self.session.guids[self.eid], self.pos, yaw, self.speed)]

    def fly(self, on):
        """On the way he looks where he flies, and when he waits, at the player."""
        self.flies, self.speed = on, 0.0
        self.session.set_props(self.eid, {"faceType": enemies.FACE_WAY, "Behavior_posture": enemies.RUN} if on else
                               {"faceType": enemies.FACE_ENTITY, "targetID": self.session.avatar_id.decode()})
        self.session.entity_call("State.HandleFromRPC", enemies.MOVE_NORMAL if on else enemies.IDLE,
                                 {"exArgs": {"path": [list(p) for p in self.points]}, "moveMode": "Chase"} if on else {}, eid=self.eid)
