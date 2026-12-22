"""One offline melee encounter driven by a local monster placement and its linked route."""

from dataclasses import dataclass, replace
import json
import math

import mpack


def number(value):
    if type(value) not in (float, int) or not math.isfinite(value):
        raise ValueError('Expected a finite number')
    return float(value)


def point(v):
    if not isinstance(v, (tuple, list)) or len(v) != 3:
        raise ValueError("Expected a 3D world position")
    result = tuple(number(x) for x in v)
    if any(abs(x) > 1e7 for x in result):
        raise ValueError("Position outside supported map range")
    return result


@dataclass(frozen=True)
class Patrol:
    prefab: str
    start: tuple
    route: tuple
    interval: float
    hp_ratio: float
    shield_ratio: float
    attack_ratio: float
    ai_type: int

    def translated(self, offset):
        def move(p):
            return tuple(x + d for x, d in zip(p, offset))
        return replace(self, start=move(self.start), route=tuple(map(move, self.route)))


def load_patrol(path):
    data = path.read_bytes()
    if path.suffix.lower() == ".json":
        layout = json.loads(data)
    else:
        layout, = mpack.unpack_all(data)
    entities = layout["Entities"]
    candidates = []
    for monster in entities.values():
        if monster.get("Type") != "Monster":
            continue
        prefab = monster.get("PrefabID", "")
        if "warbeast" not in prefab.lower():
            continue
        props = monster["Property"]
        path_entity = entities.get(props.get("patrolPath"))
        if not path_entity or path_entity.get("Type") != "MonsterAIPath":
            continue
        if not monster.get("Perception") or not monster.get("TargetSelect"):
            continue
        ai = monster["AI"]
        route = tuple(point(n["Property"]["node"]) for n in path_entity["Property"]["nodeList"])
        if len({(p[0], p[2]) for p in route}) < 2:
            continue
        start = point(props["position"])
        interval = number(ai["defaultTickInterval"])
        hp, shield, attack = (number(props[k]) for k in
                              ("initHpRatio", "initShieldRatio", "initSkillAttackRatio"))
        if not (0 < interval <= 10 and 0 < hp <= 1 and 0 <= shield <= 1 and 0 < attack <= 10):
            continue
        candidates.append(Patrol(prefab, start, route, interval, hp, shield, attack, ai["AIType"]))
    if not candidates:
        raise ValueError("No eligible melee monster with a linked, non-stationary patrol")
    # Stable choice independent of dictionary ordering. Ignore the rest of the encounter.
    return min(candidates, key=lambda p: (p.start, p.prefab, p.route))


def walk(start, end, distance):
    gap = math.dist(start, end)
    if gap <= distance:
        return end
    return tuple(a + (b - a) * distance / gap for a, b in zip(start, end))


@dataclass
class Actor:
    position: tuple
    hp: float = 100.0
    shield: float = 25.0

    def hurt(self, amount):
        absorbed = min(self.shield, amount)
        lost = min(self.hp, amount - absorbed)
        self.shield -= absorbed
        self.hp -= lost
        return absorbed + lost

    def props(self):
        return dict(hp=self.hp, maxhp=100.0,
                    shield=self.shield, maxshield=25.0)


class Encounter:
    # Test rules, not recovered game balance. Distances are in layout units.
    dt = 1 / 30
    detect = 7.5
    reach = 1.7
    windup = .6
    recovery = 1.1
    patrol_speed = 2.4
    chase_speed = 4.0
    shot_delay = .28

    def __init__(self, patrol, player):
        self.patrol = patrol
        self.enemy = Actor(patrol.start, 100 * patrol.hp_ratio, 25 * patrol.shield_ratio)
        self.player = Actor(player, shield=100.0)
        self.state = "patrol"
        self.waypoint = 0
        self.visited = 0
        self.time = self.timer = self.sense = self.reload = 0.
        self.last_shot = 0
        self.last_event = "Patrolling"

    @property
    def over(self):
        return not self.enemy.hp or not self.player.hp

    def engage(self):
        self.state = "chase"
        self.last_event = "Detected"

    def step(self):
        if self.over:
            return
        self.time += self.dt
        self.reload = max(0., self.reload - self.dt)
        self.timer = max(0., self.timer - self.dt)
        pos, dest = self.enemy.position, self.player.position
        gap = math.dist(pos, dest)
        if self.state == "patrol":
            self.sense += self.dt
            if self.sense + 1e-9 >= self.patrol.interval:
                self.sense = max(0., self.sense - self.patrol.interval)
                if gap <= self.detect:
                    self.engage()
            if self.state == "patrol":
                route = self.patrol.route
                goal = route[self.waypoint]
                self.enemy.position = walk(pos, goal, self.patrol_speed * self.dt)
                if self.enemy.position == goal:
                    self.waypoint = (self.waypoint + 1) % len(route)
                    self.visited += 1
                return
        if self.state == "chase":
            if gap > self.reach:
                self.enemy.position = walk(pos, dest, self.chase_speed * self.dt)
            else:
                self.state, self.timer = "windup", self.windup
                self.last_event = "Attack incoming"
        elif self.state == "windup" and self.timer < 1e-9:
            if gap <= self.reach:
                damage = self.player.hurt(15 * self.patrol.attack_ratio)
                self.last_event = f"Player hit for {damage:g}"
            else:
                self.last_event = "Dodged"
            self.state, self.timer = "recover", self.recovery
            if not self.player.hp:
                self.state, self.last_event = "defeat", "Player down"
        elif self.state == "recover" and self.timer < 1e-9:
            self.state = "chase"

    def take_hit(self):
        if self.over or self.reload > 0:
            return False
        self.reload = self.shot_delay
        self.last_shot += 1
        damage = self.enemy.hurt(30.)
        if self.state == "patrol":
            self.engage()
        self.last_event = f"Enemy hit for {damage:g}"
        if not self.enemy.hp:
            self.state, self.last_event = "victory", "Enemy down"
        return True
