"""Lifts and moving platforms of the missions, strikes, operations and raids.

The client does not move them. It follows the places that the server sends, as with an enemy. The server also has to notice that the player
steps on one, and tells the client (EnterTriggerRadar). That calls GetOnPlatform with his place on it, and waits for his property platformId.
From then on his positions are those on the platform, until LeaveTriggerRadar and GetOffPlatform.

Where a platform begins and where it ends is in the level script. When it starts and how fast it is was known to the live server alone: here a
lift starts when the player stands on it and has to go where it leads."""
import asyncio
import math
import time

import enemies
import gate
import missions

STEP = 0.1  # seconds between two places that the server sends
DELAY = 1.0  # beginMoveDelayTime is 1 for all of them
SPEED, LONGEST = 5.0, 25.0  # metres a second; seconds: a longer way goes faster. Both are ours
PAUSE = 2.0  # seconds that a swinging one waits at its ends. It is ours
BELOW, ABOVE = -3.0, 2.5  # metres: so high above the middle of a platform and above its upper side one stands on it
AGAIN = 2.0  # seconds after which the client is told again
SMALLEST = 3.0  # metres: some have no size in the level script
NEAR = 14.0  # metres: a lift comes to the end where the player waits
STAND, MOVE = 0, 1  # UConst.MovingPlatformState
# What the client wants to know about them, from the level script
KNOWS = ("charid", "scaleVec3", "shapeType", "shapeArgs", "shapeOffset", "shapeLayer", "shapeList", "editModelRBOffset", "isDoor", "moveAudio",
         "startAudio", "stopAudio", "reverseMoveAudio", "reverseStartAudio", "reverseStopAudio", "openEditDynamicShadow")


class Platform:
    def __init__(self, eid, index, how, stops, size, middles, yaws):
        self.eid, self.index, self.how, self.stops, self.size = eid, index, how, stops, size
        self.middles, self.yaws = middles, yaws  # at each stop: how far its middle is from its place, and its direction
        self.middle, self.yaw = middles[0], yaws[0]
        self.pos, self.at, self.to, self.wait = stops[0], 0, None, 0.0  # its place; the number of the stop it is at, or goes to; when it goes
        self.way = []  # the points on its way there
        self.came = 0  # which way it has brought the player (1 or -1), as long as he stands on it

    def world(self, x, y, z):
        """A place on the platform, as one in the world."""
        sin, cos = math.sin(self.yaw), math.cos(self.yaw)
        return self.pos[0] + x * cos + z * sin, self.pos[1] + y, self.pos[2] - x * sin + z * cos

    def has(self, place, more=0.0):
        """Whether somebody stands on it."""
        size = self.size
        x, y, z = (a - b - c for a, b, c in zip(place, self.pos, self.middle))
        sin, cos = math.sin(self.yaw), math.cos(self.yaw)
        x, z = x * cos - z * sin, x * sin + z * cos
        return abs(x) < size[0] / 2 + more and abs(z) < size[2] / 2 + more and BELOW < y < size[1] / 2 + ABOVE + more

    def turn(self, part):
        """It turns this part of what is left to turn on its way."""
        self.yaw += math.remainder(self.yaws[self.to] - self.yaw, math.tau) * part
        self.middle = tuple(a + (b - a) * part for a, b in zip(self.middle, self.middles[self.to]))


class Platforms:
    def __init__(self, session):
        self.session, self.all, self.on, self.timer = session, {}, None, None  # on: the one that he stands on
        self.spot = 0.0, 0.0, 0.0  # his place on it
        self.told = None  # the one that the client was told about, and when

    def furnish(self, things, dungeon):
        """Puts them into the place."""
        self.leave()
        for index, (key, (how, stops)) in enumerate(missions.platforms(dungeon).items(), 1):
            thing = things[key]
            own, yaw, middles = thing["Property"], math.radians(missions.turn(things, thing)), missions.middles(thing, stops)
            eid = self.session.create_in_space(thing["Type"], {
                **missions.ids(things, key), "platformIdx": index, "state": STAND,
                **{name: own[name] for name in KNOWS if own.get(name) not in (None, "", [])}}, stops[0])
            size = [max(side, SMALLEST) for side in own.get("mapExportSize") or (0.0, 0.0, 0.0)]
            # directionNavEnd is 0 as well when nobody has set it. If its middle is somewhere else at the end, it does turn
            turns = own.get("directionNavEnd") or math.dist(middles[0], middles[-1]) > 0.5
            yaws = [yaw] * (len(stops) - 1) + [math.radians(own.get("directionNavEnd") or 0.0) if turns and len(stops) > 1 else yaw]
            self.all[eid] = Platform(eid, index, how, stops, size, middles, yaws)
        if self.all:
            self.timer = asyncio.get_running_loop().call_later(STEP, self.tick)

    def leave(self):
        """The player goes to another place. If the client still thought him on a platform, his positions there would be nonsense."""
        self.get_off()
        if self.timer:
            self.timer.cancel()
        self.all, self.on, self.told, self.timer = {}, None, None, None

    def feel(self):
        """Tells the client when the player steps on a platform, or off it."""
        player, place, now = self.session.avatar_id.decode(), self.session.position, time.monotonic()
        if self.on:
            if not self.on.has(place, 0.5):
                self.session.entity_call("LeaveTriggerRadar", player, eid=self.on.eid)
            return
        found = next((platform for platform in self.all.values() if platform.has(place)), None)
        if found and (not self.told or self.told[0] is not found or now - self.told[1] > AGAIN):
            self.told = found, now
            self.session.entity_call("EnterTriggerRadar", player, eid=found.eid)
        elif not found:
            self.told = None

    def get_on(self, eid, x, y, z):
        if eid not in self.all:
            return
        self.on = self.all[eid]
        self.session.position = self.stands((x, y, z))
        self.session.set_attr(self.session.avatar_id, ["platformId"], eid.decode())
        self.session.log(f"platform {self.on.index}: the player gets on at {self.on.pos}")

    def stands(self, spot):
        """His place in the world. If he stands still on a platform that moves, the client says nothing."""
        self.spot = spot
        return self.on.world(*spot)

    def get_off(self):
        if self.on:
            self.session.set_attr(self.session.avatar_id, ["platformId"], "")
            self.session.log(f"platform {self.on.index}: the player gets off at {self.on.pos}")
            self.on.came = 0
        self.on = self.told = None

    def tick(self):
        self.timer = asyncio.get_running_loop().call_later(STEP, self.tick)
        moved, now = [], time.monotonic()
        for platform in self.all.values():
            if platform.to is None:
                self.decide(platform, now)
            if platform.to is not None and now > platform.wait:
                moved.append(self.advance(platform))
        if moved:
            self.session.call("update_aoi_info", b"".join(gate.pb_field(1, info) for info in moved), quiet=True)
            if self.on:
                self.session.position = self.on.world(*self.spot)
                self.session.gets_somewhere()

    def decide(self, platform, now):
        """Whether it has to go to another stop."""
        stops, session, at = [*map(missions.shifted, platform.stops, platform.middles)], self.session, platform.at
        if platform.how == missions.SWING:
            return self.send(platform, 1 - at, now + PAUSE)
        if platform.how != missions.RIDE or session.combat.dead or not session.arrived or session.position is None:
            return None
        if self.on is platform:
            step = session.story[session.step] if 0 <= session.step < len(session.story) else {}
            goal = step["at"] if "go" in step else session.trove.goal
            far = [math.dist(stop, goal) for stop in stops] if goal else []
            to = min(range(len(stops)), key=far.__getitem__) if far else at
            to = at + (to > at) - (to < at)
            if to - at == -platform.came:  # not back at once with him, he has just come from there
                to = at
        else:
            near = min(range(len(stops)), key=lambda number: math.dist(stops[number], session.position))
            to = near if math.dist(stops[near], session.position) < NEAR and self.on is None else at
        return self.send(platform, to, now + DELAY) if to != at else None

    def send(self, platform, to, when):
        platform.to, platform.wait, platform.way = to, when, list(missions.rails(self.session.mission, platform.pos, platform.stops[to]))
        self.session.set_props(platform.eid, {"state": MOVE, "curMovingDestPos": list(platform.stops[to])})

    def advance(self, platform):
        """One step on its way: the PositionInfo."""
        goal, start = platform.stops[platform.to], platform.stops[platform.at]
        speed = max(SPEED, math.dist(start, goal) / LONGEST)
        left, rest = speed * STEP, sum(map(math.dist, [platform.pos, *platform.way], platform.way))
        platform.turn(min(1.0, left / max(rest, 0.01)))
        while platform.way and left > 0:
            away = math.dist(platform.pos, platform.way[0])
            if away > left:
                platform.pos = tuple(a + (b - a) * left / away for a, b in zip(platform.pos, platform.way[0]))
            else:
                platform.pos = platform.way.pop(0)
            left -= away
        if not platform.way:
            platform.came = platform.to - platform.at if self.on is platform else 0
            platform.at, platform.to, speed = platform.to, None, 0.0
            self.session.set_props(platform.eid, {"state": STAND})
        return enemies.position_info(self.session.guids[platform.eid], platform.pos, platform.yaw, speed)
