"""The large detectors of Shifting Gates (docs/shifting_gates.md; in the client "TroveMiner"). There is one in each sector, from time to time.
Whoever holds the point under it makes it work, and then it throws out Data every five seconds, until it stops. Enemies come for it."""
import math
import random
import re
import time

import contracts
import gate
import missions
import surprises

WORKS, EVERY = 75.0, 5.0  # destroyTimeAfterActive and activeInterval of the detector in the level script: seconds
AROUND = 6.0, 12.0  # where its Data falls (minRadius, radius): metres
HOLD, YIELD = 8.0, 2  # seconds to hold the point, and how much Data at a time; ours
FIRST, AGAIN = 45.0, 60.0  # seconds after he has come into the sector, and after the last one; ours
WAVES, NUMBER = (0.0, 25.0, 50.0), 3  # when enemies come, and how many at each of two spots; ours
TAKEN = {"A": "ts01176", "B": "ts01173", "C": "ts01174"}  # MessageData: "... detector has been occupied!"
CLOSING, SOON = {"A": "ts01177", "B": "ts01178", "C": "ts01179"}, 10.0  # "... will soon shut down", with a clock of ten seconds
ACTIVE = 2  # Status_state


class Detector:
    """That of the sector that the player is in. trove: the match (trove.Trove)."""
    def __init__(self, trove):
        self.trove, self.session = trove, trove.session
        self.things = {}  # {name: (key, thing)} of the level scripts
        self.there, self.next = {}, math.inf  # name -> entity; when there is one
        self.point, self.waves = None, []
        self.ends = self.drops = math.inf  # when it stops, and when there is more Data
        self.warned = False

    def clear(self):
        """It is over, or he leaves the sector."""
        for eid in self.there.values():
            self.session.remove_entity(eid)
        if self.there:
            self.trove.mark(self.icon, False)
        self.there, self.point, self.waves = {}, None, []
        self.ends = self.drops = math.inf
        self.warned = False

    def arrive(self, now):
        self.clear()
        self.things = self.trove.things
        self.next = now + FIRST

    def named(self, *endings):
        """Names of things of the detector in this sector: the script calls them "矿机-A区域", "A-矿机常驻" and the like."""
        return [name for name in self.things if name and self.trove.sector in name and "矿机" in name and name.endswith(endings)]

    @property
    def icon(self):
        return self.trove.icon_of(self.things[self.named("区域")[0]][0])

    def make(self, name, **props):
        self.there[name] = self.trove.make(name, **props)

    def appear(self):
        miner, point = self.named("区域")[0], self.named("占领点")[0]
        self.make(miner, charid=self.things[miner][1]["Property"]["charid"], Status_state=0)
        self.make(point, **contracts.empty(self.things[point][1]["Property"]))
        for name in self.named("刚刷出", "矿机常驻"):
            self.make(name)
        self.trove.mark(self.icon, True)
        self.point = contracts.Point(self.trove, self.there[point], missions.place(self.things[point][1]), HOLD)

    def work(self, now):
        """The player has it."""
        miner = self.named("区域")[0]
        key, begun = self.things[miner][0], time.time()
        self.point, self.ends, self.drops = None, now + WORKS, now + EVERY
        self.waves = [now + after for after in WAVES]
        self.session.remove_entity(self.there.pop(self.named("占领点")[0]))
        for name in self.named("占领特效"):
            self.make(name)
        self.session.set_props(self.there[miner], {"Status_state": ACTIVE, "nextDropTime": begun + EVERY})
        self.session.set_attr(self.trove.data, ["activeMiners", key], {"entityKey": key, "startTime": begun, "endTime": begun + WORKS},
                              gate.PROP_AMAP)
        self.say(TAKEN)

    def say(self, messages):
        self.session.entity_call("ShowTipsByMessageID", messages[self.trove.sector], eid=self.session.avatar_id)

    def tick(self, now):
        if not self.there:
            if now >= self.next and time.time() + (5 * EVERY if self.trove.event == surprises.STREAM else WORKS) < self.trove.ends:
                self.appear()
        elif self.point:
            if self.point.tick(now):
                self.work(now)
        elif now >= self.ends:
            self.clear()
            self.next = now + AGAIN
        else:
            self.give(now)

    def spots(self):
        """Where there is one."""
        return [missions.place(self.things[name][1]) for name in self.there if name in self.named("区域")]

    def give(self, now):
        miner = self.named("区域")[0]
        if now >= self.drops:
            self.drops += EVERY
            self.session.set_props(self.there[miner], {"nextDropTime": time.time() + EVERY})
            x, y, z = missions.place(self.things[miner][1])
            number = YIELD * (2 if self.trove.double else 1) * (2 if self.trove.event == surprises.STREAM else 1)
            self.trove.drop(number, (x, y, z), AROUND)
            self.session.research.happened("AddDrop", number, itemID=self.trove.PIECE, reason="TroveMiner")  # that he picks it up is not checked
        if self.waves and now >= self.waves[0]:
            self.waves.pop(0)
            for spot in random.sample(self.trove.stands(re.compile(rf"{self.trove.sector}-矿机-(基础|额外)-\d")), 2):
                self.trove.guard(spot, NUMBER)
        if not self.warned and now >= self.ends - SOON:
            self.warned = True
            self.say(CLOSING)
