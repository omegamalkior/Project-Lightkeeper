"""The two ball games of Haven (issue #71, docs/football.md): a match of two sides, and a tour, on which a ball goes through three
goals across the place. The client has the physics: it says where a ball is, that somebody pushes it, and which goal it is in.
We pass that on, count, and bring the next ball. What there is and where is in its level script "FootBall" (runtime/levels, made
by tools/gamedata.py from the user's own copy). The order of things and their times are those of a recording."""
import asyncio
import itertools
import math
import random
import time

import gate
import strikes

SCRIPT, HAVEN = "FootBall", 100101
MATCH, TOURS = "足球管理器PVP", [f"足球管理器PVE{n}" for n in range(1, 5)]  # the managers
BALLS = ["足球" + n for n in ("1.1", "2.1", "1.3", "2.2", "1.2", "2.3")]  # of the match, one after the other: big, small, big...
FIREWORKS = [f"大成功烟花{n}" for n in range(1, 8)]
SHOWN, SCORED, GONE = 1 << 48, 5 << 48, 5 << 48 | 3  # Status_state of a ball or a goal
RUNNING, OVER = 0, 2  # Status_state of a manager
# The pond and Radegast's hall: from there the ball of a tour comes back. How far around, and up to which height: the script only
# has their middle, so that is ours. In the pond a ball lies at 4.4
TRAPS = {"鱼池雷达": (14.0, 5.4), "瑞德加斯房间雷达": (20.0, 12.0)}
ABYSS = -10.0  # what is lower than this has fallen out of Haven
OUT = 5.0  # seconds off the field until the match gets another ball; ours
RED, BLUE = 1, 2  # teamId (UConst.FootBallTeamEnum)
COLOURS = {RED: "red", BLUE: "blue"}
JOIN = {RED: 159, BLUE: 160}  # at a goal (InteractData)
JOINED = {RED: "ts01222", BLUE: "ts01223"}  # what the client says then
PLACED = {RED: "ts01238", BLUE: "ts01239"}  # and when we have chosen the side
CHEER = {1342: 20.0, 1345: 10.0, 1538: 20.0}  # BuffInfo: for a goal of a tour, a match, a tour; seconds


class Game:
    """A manager with its goals and a ball."""
    def __init__(self, football, name):
        self.football, self.session, self.level = football, football.session, football.level
        self.rules = self.level[name]["Property"]
        self.manager = self.create("FootBallManager", self.level.keys[name], avatarDict={}, scoreDict={}, Status_state=RUNNING)
        self.goals = {}  # entity id -> what the level script says about it
        self.ball, self.place, self.pushes = None, None, 0

    def create(self, cls, key, **props):
        return self.football.create(cls, key, **props)

    def later(self, seconds, what, *args):
        self.football.later(seconds, what, *args)

    def status(self, eid, state):
        self.session.set_props(eid, {"Status_state": state})

    def goal(self, key, choices=()):
        eid = self.create(
            "FootBallGoal", key, sunshinePrefabID=self.level.things[key]["PrefabID"], BornStatus_bornState=2, Status_state=SHOWN,
            Interact_num=1, Interact_cfgs=[gate.interact_cfg(number, "") for number in choices])
        self.goals[eid] = self.level.things[key]["Property"]

    def kick_off(self, key):
        """A new ball."""
        size = self.level.things[key]["Edit"].get("localScale") or 1.0
        self.ball, self.pushes = self.create(
            "FootBall", key, scale=size, radius=size / 2, level=10, camp=0, hp=468.0, maxhp=468.0, maxshield=234.0,
            finalValue={"maxHP": 468.0, "maxShield": 0.0, "speed": 5.0}, materialIDOnCreate="sm70248", materialIDOnDestroy="sm70247",
            Status_state=SHOWN), 0
        self.place = self.level.things[key]["Property"]["position"]
        self.football.watch(self.ball, self)

    def moved(self, state):
        """The client of the player who has pushed the ball last says where it is, some ten times a second."""
        me, self.place = self.session.avatar_id.decode(), state["pos"]
        if state["isPush"]:
            self.pushes += 1
            self.session.set_props(self.ball, {"lastPushFrameIndex": self.pushes, "lastPushAvatarId": me})
        self.session.entity_call("RespSyncByClient", me, {**state, "frame": self.pushes}, eid=self.ball)
        goal = (state.get("goal") or "").encode()
        if goal in self.goals:
            self.end_ball()
            self.scored(goal)

    def end_ball(self):
        """Nobody moves the ball any more."""
        self.session.set_props(self.ball, {"lastPushAvatarId": ""})
        self.football.watch(self.ball, None)
        self.later(0.15, self.football.remove, self.ball)

    def say(self, message, **params):
        """A line in the chat."""
        self.session.entity_call(
            "Chat.OnServerSystemMsg", 4, 1, {"msgId": "football_" + message, "msgParams": params}, eid=self.session.avatar_id)

    @property
    def player(self):
        return self.session.avatar.get("name", "")


class Match(Game):
    """Red against blue: the first side with five goals wins."""
    def __init__(self, football):
        super().__init__(football, MATCH)
        for key in self.rules["goals"]:
            self.goal(key, [JOIN[self.level.things[key]["Property"]["teamId"]]])
        self.balls, self.score, self.out = itertools.cycle(BALLS), {}, None  # out: the ball that has left the field
        self.next_ball()

    def next_ball(self, goal=None):
        if goal:
            self.status(goal, SHOWN)
        self.kick_off(self.level.keys[next(self.balls)])

    def moved(self, state):
        super().moved(state)
        if self.off() and self.out != self.ball:
            self.out = self.ball
            self.later(OUT, self.fetch, self.ball)

    def off(self):
        """Whether the ball is off the field. The client says so too (leaveArea), but not when it is far away from the player."""
        return not all(low < x < high for low, x, high in zip(self.rules["minSafeArea"], self.place, self.rules["maxSafeArea"]))

    def fetch(self, ball):
        self.out = None
        if ball in self.football.balls and self.off():
            self.end_ball()
            self.next_ball()

    def join(self, goal=None):
        """The player wants to play on the side of this goal. None: any side; he has pushed the ball, and the client has asked."""
        tips = JOINED if goal else PLACED
        goal = goal or next(eid for eid, rules in self.goals.items() if rules["teamId"] == RED)
        self.session.set_attr(self.manager, ["avatarDict", self.session.avatar_id.decode()], goal.decode())
        self.session.entity_call("ShowTipsByMessageID", tips[self.goals[goal]["teamId"]], eid=self.session.avatar_id)

    def left(self):
        """The player has been off the field for a while, and does not play any more."""
        self.session.set_attr(self.manager, ["avatarDict", self.session.avatar_id.decode()], None)

    def scored(self, goal):
        """The ball is in the goal of one side: the other one has scored, whoever it was."""
        side = RED + BLUE - self.goals[goal]["teamId"]
        self.score[side] = self.score.get(side, 0) + 1
        self.session.set_attr(self.manager, ["scoreDict", side], self.score[side])
        self.say(COLOURS[side] + "_goal", num_0=self.player)
        self.status(goal, SCORED)
        if self.score[side] < self.rules["winScore"]:
            self.later(4.6, self.next_ball, goal)
            return
        self.status(self.manager, OVER)
        self.football.cheer(self.rules["sucBuffID"])
        self.later(1.0, self.say, COLOURS[side] + "_win")
        self.later(12.0, self.again, goal)

    def again(self, goal):
        self.score = {}
        self.say("pvp_init")
        self.status(self.manager, RUNNING)
        for name in "avatarDict", "scoreDict":
            self.session.empty_map(self.manager, name)
        self.next_ball(goal)


class Tour(Game):
    """A ball that has to go through three goals, one after the other."""
    def __init__(self, football, name):
        super().__init__(football, name)
        self.name, self.stage = name, 0
        points = self.level.things[self.rules["resetPoints"]]["Property"]["resetPosList"]
        self.points = [point["Property"]["resetPos"] for point in points]  # where a lost ball comes back
        self.goal(self.rules["goals"][0])
        self.kick_off(self.rules["balls"][0])

    def moved(self, state):
        super().moved(state)
        if self.ball in self.football.balls and self.lost(state["pos"]):
            self.place = min(self.points, key=lambda point: math.dist(point, state["pos"]))
            self.session.entity_call("RespSyncByClient", "", {
                "frame": self.pushes, "pos": self.place, "vel": [0.0, 0.0, 0.0], "stop": True}, eid=self.ball)

    def lost(self, place):
        """Whether the ball is where it does not belong."""
        for name, (around, top) in TRAPS.items():
            x, _, z = self.level.position(name)
            if place[1] < top and math.dist((x, z), (place[0], place[2])) < around:
                return True
        return place[1] < ABYSS

    def end_ball(self):
        """The ball goes on to the next goal, except from the last one."""
        if self.stage == len(self.rules["goals"]) - 1:
            super().end_ball()

    def scored(self, goal):
        rules = self.goals.pop(goal)
        self.status(goal, SCORED)
        self.later(rules["dieTime"], self.gone, goal)
        self.football.cheer(rules["sucBuffID"])
        self.stage += 1
        if self.stage < len(self.rules["goals"]):
            self.session.set_props(self.manager, {"stage": self.stage})
            self.say("pve_suc", num_0=self.player)
            self.goal(self.rules["goals"][self.stage])
        else:
            self.status(self.manager, OVER)
            for name in FIREWORKS:
                self.later(10.0, self.football.remove, self.create("SceneEffect", self.level.keys[name]))
            self.later(0.4, self.football.remove, self.manager)
            self.later(2.4, self.football.next_tour, self)

    def gone(self, goal):
        self.status(goal, GONE)
        self.football.remove(goal)


class Football:
    """The ball games around a session's player."""
    def __init__(self, session):
        self.session = session
        self.leave()

    def leave(self):
        """The player travels. The client drops everything by itself."""
        self.level, self.match, self.tour = None, None, None
        self.balls = {}  # entity id -> the game it belongs to

    def arrive(self):
        """The player stands in a new place."""
        self.leave()
        if self.session.spaceno != HAVEN:
            return
        try:
            self.level = strikes.level(SCRIPT)
            self.match, self.tour = Match(self), Tour(self, random.choice(TOURS))
        except OSError:
            self.session.log("football: the level script FootBall is missing in runtime/levels (tools/gamedata.py makes it)")
        except KeyError as missing:
            self.session.log(f"football: the level script FootBall has no {missing}; is it that of another client?")

    def next_tour(self, old):
        self.tour = Tour(self, random.choice([name for name in TOURS if name != old.name]))

    def use(self, eid):
        """The player has used something: the button at a goal?"""
        if self.match and eid in self.match.goals:
            self.match.join(eid)

    def later(self, seconds, what, *args):
        """what(*args) after some seconds, if the player is still here."""
        level, space = self.level, self.session.space_id
        asyncio.get_running_loop().call_later(
            seconds, lambda: self.level is level and self.session.space_id == space and what(*args))

    def create(self, cls, key, **props):
        """A thing of the level script. The client knows the rest of it."""
        thing = self.level.things[key]
        return self.session.create_in_space(cls, {
            "belongEtsName": SCRIPT, "instanceID": key, "entityKey": key, "createTime": time.time(),
            "rotation": list(self.level.turn(thing)), **props}, self.level.place(thing))

    def remove(self, eid):
        self.session.remove_entity(eid)

    def watch(self, ball, game):
        """A ball is in play in this game, or not any more (None). The client also reports the hits on it."""
        self.balls[ball] = game
        if game is None:
            del self.balls[ball]
        self.session.set_props(self.session.avatar_id, {"SkillLite_assistReportList": [eid.decode() for eid in self.balls]})

    def cheer(self, buff):
        """The player gleams for a while."""
        me, number, now, seconds = self.session.avatar_id, next(self.session.combat.numbers), time.time(), CHEER.get(buff, 10.0)
        for name, value in (
                ("BuffLite_syncBuffData", {"cid": number, "buffID": buff, "buffLevel": 1, "stackNum": 1, "casterID": me.decode()}),
                ("BuffLite_detailBuffData", {
                    "cid": number, "maxStackNum": 1, "startTime": now, "endTime": now + seconds, "duration": seconds,
                    "effectInterval": 0.0, "casterCamp": 2, "cancelType": 0, "KeepMaxDuration": 0, "targetID": me.decode()})):
            self.session.set_attr(me, [name, number], value, gate.PROP_AMAP)
            self.later(seconds, self.session.set_attr, me, [name, number], None)


class Handlers:
    """The client's calls about the ball games, for GateSession."""
    def cs_ReqSyncByClient(self, eid, state, *rest):
        if game := self.football.balls.get(eid):
            game.moved(state)

    def cs_AvatarJoinPVP(self, eid, *rest):
        if self.football.match:
            self.football.match.join()

    def cs_AvatarLeaveArea(self, eid, *rest):
        if self.football.match:
            self.football.match.left()
