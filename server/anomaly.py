"""The Prime Anomalies of Shifting Gates (docs/shifting_gates.md; in the client "TroveBoss"). In the second part of a match two gates open in one of
the sectors. They lead to a boss, high above. He leaves a Data Nucleus. Whoever picks it up has to stay alive for 60 seconds, and then it counts."""
import math
import random
import re
import time

import gate
import missions
import rewards
import surprises
import trials

BOSSES = {  # sector -> {name in the level script: (enemy, picture)}
    "A": {"队长": ("Trove_Fallen_Captain_Blade_Boss", "icon_boss_captain"),
          "蜘蛛": ("Trove_Fallen_Walker_Default_Boss_Parent", "icon_boss_walker"),
          "九头蛇": ("Trove_S2_Vex_Hydra_TorchHammer_Boss", "icon_boss_hydra")},
    "B": {"欧哥": ("Trove_Hive_Ogre_EyeBlast_Boss", "icon_boss_ogre"), "死灵": ("Trove_Hive_Shrieker_Boss", "icon_boss_shrieker"),
          "女妖": ("Trove_Vex_Harpy_Boss", "icon_boss_harpy")},
    "C": {"魔眼": ("Trove_Fallen_BigMom_Boss", "icon_boss_servitor"), "女巫": ("Trove_Hive_Wizard_DarknessBlast_Boss", "icon_boss_wizard"),
          "米诺陶": ("Trove_S2_Vex_Minotaur_LineRifle_Boss", "icon_boss_minotaur")}}
FIRST, NEXT, WARNING = 180.0, 105.0, 30.0  # seconds: the first part of a match (TROVE_STAGE_DISPLAY_TIME); from the first one to the second
# (ours); how long before it comes the client says so (its message)
SOON = {"B": "ts01166"}  # MessageData: "A Prime Anomaly will appear in the Ice Field in 30s". There is none for the other sectors
HERE = "ts01167"  # "A Prime Anomaly has appeared. Let the hunt begin!"
UNKNOWN, COMES, ALIVE, FIGHT, DEAD = 0, 1, 2, 3, 5  # UConst.TroveBossState
ACTIVE, INTO = 2, 3.0  # Status_state of a gate; metres
NUCLEUS, CARRIES, TRANSLATION = 9200008, 2454, 60.0  # ItemData; BuffInfo "TrovePredator", with its seconds
WORTH, ARENA = 50, 32  # Data for a nucleus, and metres around the boss; ours
TEAMS = 6  # players that fight him in the live game, two fireteams of three (its message ts01217). He has a sixth of his health for one


def enemy(session, prefab, at, yaw, spots, props=None):
    """The boss comes. spots: where the player comes in, on the same floor."""
    floor = [at, *spots]
    for east in range(-ARENA, ARENA + 1):
        for north in range(-ARENA, ARENA + 1):
            x, z = round(at[0] + east), round(at[2] + north)
            session.enemies.ground.heights[x, z] = min(floor, key=lambda one: math.dist((x, z), one[::2]))[1]
    boss = session.enemies.come("anomaly", [prefab], at, yaw, None, props or {}).members[0]
    health = session.monsters[boss.eid] / TEAMS
    session.monsters[boss.eid] = session.full[boss.eid] = health
    session.set_props(boss.eid, {"maxhp": health, "hp": health, "finalValue": {"maxHP": health}})
    return boss


class Anomaly:
    """One of a match. trove: the match (trove.Trove); begins: when it comes (time.time())."""
    def __init__(self, trove, sector, begins):
        self.trove, self.session, self.sector, self.begins = trove, trove.session, sector, begins
        self.name = random.choice([*BOSSES[sector]])
        self.prefab, self.picture = BOSSES[sector][self.name]
        self.things = trove.things
        self.key, self.thing = next(entry for entry in self.things.values() if entry[1].get("PrefabID") == self.prefab)
        self.state, self.there, self.boss, self.inside = UNKNOWN, [], None, False
        self.doors, self.exits = {}, {}  # spot -> where it leads
        self.trial = None  # what is special about him

    def tell(self, state, until=0.0):
        """The client's list and map. until: a clock."""
        self.state = state
        self.session.set_attr(self.trove.data, ["bossStatus", self.key], {
            "bossID": self.key, "bossIcon": self.picture, "bossState": state, "countdownTime": until,
            "camps": [self.trove.camp] if self.inside else []}, gate.PROP_AMAP)

    def say(self, message):
        self.session.entity_call("ShowTipsByMessageID", message, eid=self.session.avatar_id)

    def gates(self, pattern):
        """{spot: where they lead}, of the gates of this boss whose names fit."""
        found = {}
        for name, (_, thing) in self.things.items():
            if thing["Type"] == "TroveBossPortal" and re.fullmatch(pattern, name or ""):
                self.there.append(self.trove.make(name, Status_state=ACTIVE, charid=thing["Property"]["charid"]))
                to = [spot for key, spot in self.trove.points.items() if key in thing["Property"]["teleportPoints"]]
                found[tuple(missions.place(thing))] = to
        return found

    def appear(self):
        self.doors = self.gates(self.name + r"传送门\d")
        for name, (_, thing) in self.things.items():
            if thing["Type"] == "TroveBossArea" and math.dist(missions.place(thing), missions.place(self.thing)) < 40.0:
                self.there.append(self.trove.make(name))
        self.tell(ALIVE)
        self.say(HERE)

    def enter(self, spots):
        session, at = self.session, tuple(missions.place(self.thing))
        spot = random.choice(spots)
        if not self.boss:
            script = missions.script(self.trove.place)
            self.boss = enemy(session, self.prefab, at, math.radians(missions.turn(script, self.thing)), spots, missions.ids(script, self.key))
            self.trial = trials.KINDS[self.name](self) if self.name in trials.KINDS else None
        self.inside = True
        session.back = spot, math.atan2(at[0] - spot[0], at[2] - spot[2])
        session.teleport(*session.back)
        self.tell(FIGHT)

    def killed(self, enemy):
        """Whether it was this one."""
        if self.trial and self.state != DEAD:
            self.trial.killed(enemy)
        if enemy is not self.boss or self.state == DEAD:
            return False
        self.tell(DEAD)
        self.end()
        self.session.rewards.lay(NUCLEUS, enemy.pos)
        self.session.rewards.lay(rewards.HEAVY_AMMO, enemy.pos)
        self.exits = self.gates("传出-" + self.name + r"传送门\d")
        return True

    def tick(self):
        now, trove = time.time(), self.trove
        if self.state == UNKNOWN and now >= self.begins - WARNING:
            self.tell(COMES, self.begins)
            if self.sector in SOON:
                self.say(SOON[self.sector])
        elif self.state == COMES and now >= self.begins:
            self.appear()
        elif self.inside and trove.near(missions.place(self.thing), 90.0):
            if self.trial and self.state == FIGHT:
                self.trial.tick(time.monotonic())
            self.leave(self.exits)
        elif self.inside:  # he has come back to life in the sector
            self.inside = False
            self.tell(self.state if self.state == DEAD else ALIVE)
        elif self.state in (ALIVE, FIGHT) and trove.sector == self.sector:
            for spot, spots in self.doors.items():
                if trove.near(spot, INTO):
                    self.enter(spots)
                    break

    def leave(self, ways):
        for spot, spots in ways.items():
            if self.trove.near(spot, INTO):
                self.inside = False
                self.session.teleport(random.choice(spots), self.session.yaw)
                self.tell(self.state)
                break

    def end(self):
        """The fight is over."""
        if self.trial:
            self.trial.finish()
            self.session.trove.surprises.tidy()
        self.trial = None

    def remove(self):
        self.end()
        for eid in self.there:
            self.session.remove_entity(eid)
        self.there = []
        if self.state != UNKNOWN:
            self.session.set_attr(self.trove.data, ["bossStatus", self.key], None)


class Hunt:
    """The anomalies of a match, and the nucleus that the player carries."""
    def __init__(self, trove):
        self.trove, self.session = trove, trove.session
        self.all, self.until, self.count = [], None, 0  # until: when the nucleus counts (time.monotonic()); how many he has

    def begin(self):
        """The match has begun."""
        start = self.trove.ends - self.trove.PLAY
        sectors = ["B", *random.sample("AC", 2 if self.trove.event == surprises.HUNTING else 1)]
        self.all = [Anomaly(self.trove, sector, start + FIRST + NEXT * number) for number, sector in enumerate(sectors)]

    def finish(self):
        for one in self.all:
            one.remove()
        for group in [group for group in self.session.enemies.groups if group.name == "anomaly"]:
            self.trove.remove(group)
        self.all = []
        self.carry(False)

    @property
    def inside(self):
        """Whether he is with one of them."""
        return any(one.inside for one in self.all)

    def tick(self, now):
        for one in self.all:
            one.tick()
        if self.until is not None and now >= self.until:
            self.carry(False)
            self.count += 1
            me = self.session.avatar_id
            self.session.entity_call("Trove.OnBlueprintSuccess", me.decode(), self.trove.area, eid=me)
            self.trove.drop(WORTH, self.session.position)
            self.trove.tell_score()

    def killed(self, enemy):
        return any([one.killed(enemy) for one in self.all])

    def hit(self, eid):
        """Whether the player has hit a thing of the fight with a boss."""
        return any([one.trial.hit(eid) for one in self.all if one.trial])

    def touched(self, eid):
        """He has touched the ray of a trap."""
        for one in self.all:
            if isinstance(one.trial, trials.Captain):
                one.trial.touched(eid)

    def pick(self):
        """He has picked up a nucleus."""
        if self.trove.data and self.until is None:
            self.carry(True)
            self.session.research.nucleus()

    def fallen(self):
        """He has died, and leaves it there."""
        if self.until is not None:
            self.carry(False)
            self.session.rewards.lay(NUCLEUS, self.session.position)

    def carry(self, has, seconds=TRANSLATION):
        if has == (self.until is not None):
            return
        self.until = time.monotonic() + seconds if has else None
        me, now = self.session.avatar_id, time.time()
        for name, value in (("syncBuffData", {"cid": CARRIES, "buffID": CARRIES, "buffLevel": 1, "stackNum": 1, "casterID": me.decode()}),
                            ("detailBuffData", {"cid": CARRIES, "maxStackNum": 1, "startTime": now, "endTime": now + seconds,
                                                "duration": seconds, "effectInterval": 1.0, "targetID": me.decode()})):
            self.session.set_attr(me, ["BuffLite_" + name, CARRIES], value if has else None)
