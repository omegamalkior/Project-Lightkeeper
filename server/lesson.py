"""The tutorial of Shifting Gates (activity 7000102, dungeon 490100; docs/shifting_gates.md). Donovan-17 leads one player through everything once:
Data and a terminal, a quest, a gate, a catapult, a Prime Anomaly and its Data Nucleus. The level script Trove_beginner has the places, and what he
says (the conversations game_Trove_Beginner01 to 038) tells the course.

In the live game two rivals wait for the player after the boss (his lines 22 to 24). There are none here."""
import math
import time

import anomaly
import combat
import contracts
import missions
import strikes

SCRIPT = "Trove_beginner"
LINE = "game_Trove_Beginner0{}"
LONGEST = 15.0  # seconds: he does not wait longer for the end of a line
ENEMIES = {"航天": ["Common_Fallen_Dreg_Pistol_Normal"] * 3,  # the level script has these three as examples, and only places for groups
           "冰原": ["Common_Hive_Acolyte_Shredder_Normal"] * 3 + ["Common_Hive_Knight_Boomer_Elite"]}
TARGET = "魔眼HVT"
HOLD, DATA = 8.0, 8  # seconds to hold the point of the quest (ours), and what it gives ("掉落块8")
NUCLEUS = 20.0  # seconds that he has to stay alive with it, not the 60 of a match; ours
ACTIVE = 2  # Status_state of a gate


class Lesson:
    """trove: the match (trove.Trove), which counts his Data as always."""
    def __init__(self, trove):
        self.trove, self.session = trove, trove.session
        self.begun, self.point = False, None
        self.beacon, self.quest = None, []
        self.sent = []  # groups that have come

    # ---- the level script ----
    def spot(self, name):
        return tuple(missions.place(self.trove.things[name][1]))

    def yaw(self, name):
        return math.radians(missions.turn(missions.script(self.trove.place), self.trove.things[name][1]))

    def at(self, name, metres):
        return self.trove.near(self.spot(name), metres)

    def back(self, name):
        """Where he comes back to life from now on."""
        self.session.back = self.spot(name), self.yaw(name)

    def say(self, number):
        self.session.quests.say(LINE.format(number))

    def talk(self, *numbers):
        """Lines one after the other."""
        for number in numbers:
            self.say(number)
            late = time.monotonic() + LONGEST
            yield from self.until(lambda: LINE.format(number) not in self.session.quests.talks or time.monotonic() > late)

    def until(self, reached):
        while not reached():
            yield 0.3

    def come(self, name, prefabs=None):
        self.sent.append(self.session.enemies.come("trove", prefabs or ENEMIES[name[:2]], self.spot(name), self.yaw(name), None, {}))
        return self.sent[-1]

    def beaten(self, *groups):
        return lambda: not any(self.session.monsters.get(enemy.eid, 0) > 0 for group in groups for enemy in group.members)

    # ---- the course ----
    def course(self):
        trove, session = self.trove, self.session
        trove.ends = math.inf
        session.set_props(session.avatar_id, {"camp": trove.camp})
        session.back = self.spot("出生点 0374"), 0.0
        donovan = "多诺万17号"
        if trove.things[donovan][1]["PrefabID"] in combat.table("BasePrefab/NpcPrefab"):
            session.create_person(trove.things[donovan][1]["PrefabID"], self.spot(donovan), math.degrees(self.yaw(donovan)))
        yield 2.0
        yield from self.talk(36, 37)
        yield from self.campus()
        yield from self.shrine()
        yield from self.talk(25, 27)
        session.back = self.spot("塔顶坐标点"), 0.0
        session.teleport(*session.back)
        yield 2.0
        yield from self.talk(33, 38)
        session.strikes.counts[trove.SCORE] = trove.stored
        session.strikes.won()

    def campus(self):
        """The Aeronautic Campus: Data, a High-Value Target, a quest and a terminal."""
        trove, session = self.trove, self.session
        trove.sector = "A"
        session.set_props(session.avatar_id, {"Trove_areaFlag": trove.area})
        self.back("复活点1")
        session.teleport(*session.back)
        yield 1.5
        yield from self.talk(1)
        yield from self.until(self.beaten(self.come("航天区-引导怪")))
        yield from self.talk(2)
        yield from self.until(lambda: trove.carried)
        target = self.come(TARGET, [trove.things[TARGET][1]["PrefabID"]])
        trove.target = target.members[0]
        yield from self.talk(29)
        yield from self.until(self.beaten(target))
        self.back("复活点2")
        yield from self.talk(9)
        self.beacon = trove.make("航占点5-交互物", **strikes.usable(contracts.START, 0, None))
        self.quest = [trove.make(name) for name in ("合约图标", "航占点5-待占领特效", "航-点点5-引导特效5")]
        yield from self.until(lambda: self.at("航占点5-交互物", 12.0))
        yield from self.talk(10)
        yield from self.until(lambda: self.begun)
        for eid in (self.beacon, *self.quest):
            session.remove_entity(eid)
        name = "航占点5-占点"
        point = trove.make(name, **contracts.empty(trove.things[name][1]["Property"]))
        self.point = contracts.Point(trove, point, self.spot(name), HOLD)
        self.come("航占点5-10%干扰怪", ENEMIES["航天"])
        yield from self.until(lambda: self.point.tick(time.monotonic()))
        session.remove_entity(point)
        trove.drop(DATA, self.spot("航占点5-掉落块8"))
        yield from self.talk(11, 12)
        self.back("复活点3")
        self.come("航天区-存块点怪-1")
        yield from self.store("A1")
        yield from self.talk(4, 5)

    def store(self, terminal):
        """He has to store what he carries."""
        trove = self.trove
        if not trove.carried:  # he has lost it all
            trove.drop(DATA, self.session.position)
        before = trove.stored
        yield from self.until(lambda: self.at("存储器" + terminal, 20.0))
        if terminal == "A1":
            yield from self.talk(3)
        yield from self.until(lambda: trove.stored > before)

    def shrine(self):
        """The Ice Field, by a gate and a catapult, and the Ogre above it."""
        trove, session = self.trove, self.session
        gate = "单向传送门-A1(→B1)"
        for name in ("导航点-传送门A1", "场景模型A1-B1"):
            trove.make(name)
        trove.make(gate, Status_state=ACTIVE)
        yield from self.talk(13)
        yield from self.until(lambda: self.at(gate, 30.0))
        self.say(14)
        yield from self.until(lambda: self.at(gate, 4.5))
        trove.sector = "B"
        session.set_props(session.avatar_id, {"Trove_areaFlag": trove.area})
        x, y, z, yaw, *_ = trove.born
        session.back = (x, y, z), yaw
        session.teleport(*session.back)
        self.come("冰原区-引导怪")
        yield 2.0
        yield from self.talk(15)
        yield from self.until(lambda: self.at("弹射器-B1新", 12.0) or self.at("传入-欧哥传送门", 90.0))
        self.back("复活点6")
        self.come("冰原区-大区-1")
        self.come("冰原区-大区-2")
        door, spot = "传入-欧哥传送门", self.spot("传入欧哥-bossB1")
        trove.make(door, Status_state=ACTIVE, charid=trove.things[door][1]["Property"]["charid"])
        trove.make("导航点-BOSS-B区欧哥")
        yield from self.until(lambda: self.at(door, 14.0))
        self.say(16)
        yield from self.until(lambda: self.at(door, 3.0))
        name = "B区boss-欧哥"
        boss = anomaly.enemy(session, trove.things[name][1]["PrefabID"], self.spot(name), self.yaw(name), [spot, self.spot("传出-欧哥传送门")])
        self.back("复活点5")
        session.teleport(spot, self.yaw("复活点5"))
        yield 2.0
        yield from self.talk(17)
        yield from self.until(lambda: session.monsters.get(boss.eid, 0) <= 0)
        session.rewards.lay(anomaly.NUCLEUS, boss.pos)
        yield from self.talk(18, 19)
        yield from self.until(lambda: trove.hunt.until is not None)
        trove.hunt.carry(False)
        trove.hunt.carry(True, NUCLEUS)
        self.say(20)
        yield from self.until(lambda: trove.hunt.count)
        out = "传出-欧哥传送门"
        trove.make(out, Status_state=ACTIVE, charid=trove.things[out][1]["Property"]["charid"])
        trove.make("离开BOSS房指引点")
        yield from self.until(lambda: self.at(out, 3.5))
        self.back("复活点7")
        session.teleport(self.spot("传出-bossB1"), self.yaw("复活点6"))
        yield 1.5
        yield from self.talk(21)
        yield from self.store("B1")

    def use(self, eid):
        if eid == self.beacon:
            self.begun = True
