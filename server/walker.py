"""The Fallen Walker, the boss of the first mission, and those that are built like it: the legs and the core (docs/prologue.md, "The Walker").

It is two entities for the client, the body and the big gun (MonsterMultiEntityData), and has weak spots that change: a leg loses its
armour and breaks, the Walker goes down, and its core is open until it stands up again. The names of the spots, their models and what a hit
on the core costs are those of the tables. How much a leg takes and how long the Walker is down was known to the live server alone: that is
ours. It stays where it is, and turns to the player like any enemy."""
import asyncio
import math
import random
import time

import combat
import enemies
import prologue
import rewards

# What the soldiers call when it goes down (DialogData, prologue.VOICE): the first time, and later
FIRST, AGAIN = ("84", "85"), (("88_1", "88"), ("88_1", "86"))
AIM = "Attack the Fallen Walker's core in its head."  # the objective from the first time on
PREFAB, GUN = "M1_Fallen_Walker_Multi_Parent_Base", "M1_Fallen_Walker_Multi_Child_Canon"
LEG, CORE = "FallenWalkerLeg", "FallenWalkerNeck"  # MonsterWeakSpotData: the groups of the legs and of the core
SHUT, OPEN, BROKEN = 0, 1, 2  # UConst.MonsterWeakSpotState
LEG_HEALTH = 0.08  # of the health of the Walker
DOWN, UP, DOWN_TIME = 209, 210, 11.0  # StateCmdType: into and out of the state Stun, in which it stands still; for how many seconds
OPENS, PULSE, WAKES = 2.3, "MS_Walker_Default_07", 2.5  # seconds until its core is open; the blow with which it comes back, and when
BRICKS = [(-549.3, 103.0, 726.4), (-557.2, 102.5, 732.7), (-543.6, 102.7, 747.1), (-537.1, 102.7, 739.6)]  # where ammunition falls from it: the posts around it
BY_SHIP, ARRIVES = 7, 6.0  # UConst.BornInfo.BORN_PERFORMANCE: a skiff brings it and lets it fall; seconds (protectedTime of the level script)
LOADS = 10.0  # seconds that the client has for the models. It leaves out as much of the skiff as they take, all of it after 4.5 s; ours
HOLDS, GIVES_UP = 8.0, 20.0  # seconds from when the client has its models until it surely keeps the direction we send (4.5 once was too short); limit
ASIDE, TWISTS = math.radians(-60), 10  # it falls to the left of the player, so that its core shows, in so many tenths of a second; estimated
AGAIN_DOWN = 0.4  # seconds until it hears that it is down a second time
SETTLES = 3.0  # seconds from there until its first attack; ours
BAR, NO_BAR = 2, 3  # UConst.MonsterHpUIEnum: its health at the top of the screen, or nowhere
FRONT, ABOVE = 4.0, 5.0  # metres from its middle to its core when it is down, and up from there to the hint, which would hide it; estimated
LIES = 8.5  # seconds until its body is gone (delayDestroyTime of BaseModel, and a little)
GLOW, HEAD = "e31005", "b_head"  # BaseModel: the red core of a Walker; the bone at which one sees it best


NEXT_TO = 6.0  # metres from its middle to the ammunition that falls from it outside of the first mission; ours


def built_like(prefab_id):
    """Whether this one has such legs."""
    return any(spot.get("group") == LEG for spot in combat.weak_spots(prefab_id).values())


class Walker:
    """What only this enemy has (Enemy.walker)."""
    def __init__(self, session, enemy):
        self.session, self.enemy, spots = session, enemy, combat.weak_spots(enemy.prefab_id)
        self.spots = {name: spot["initialState"] for name, spot in spots.items()}  # name -> its state
        self.legs = {name: 0.0 for name, spot in spots.items() if spot.get("group") == LEG}  # those that are left, and what they have taken
        self.core = next((name for name, spot in spots.items() if spot.get("group") == CORE), None)
        self.nudge = 0.001  # radians: see twist
        self.until, self.falls = 0.0, 0  # it is down until then; how often it has been

    def show_bar(self, mode):
        """Where the client shows its health: (mode, MonsterHpUIGlobalTypeEnum.BOSS, one line, whose)."""
        self.session.entity_call("SetMonsterHpUI", mode, 0, [1], [self.enemy.eid.decode()], eid=self.session.avatar_id)

    @property
    def closed(self):
        """The weak spots that are none now: a hit there is like any other."""
        return {name for name, state in self.spots.items() if state != OPEN}

    def show(self, name, state):
        self.spots[name] = state
        self.session.set_attr(self.enemy.eid, ["WeakSpot_weakSpotData", name, "state"], state)
        if name == self.core and state == OPEN:
            self.session.entity_call("SFX.PlayEffectOnHitBoneByServer", self.enemy.eid.decode(), GLOW, "", [0.0, 0.0, 0.0], -1, HEAD, eid=self.enemy.eid)
        elif name == self.core:
            self.session.entity_call("SFX.ClearEffectByServer", GLOW, True, eid=self.enemy.eid)

    def hit(self, spot, amount):
        """The player has hit it there ("": no weak spot, None: a blow that does not say where). Returns what that costs."""
        if spot and spot == self.core and self.spots[spot] == OPEN:
            amount *= 1 + combat.weak_spots(self.enemy.prefab_id)[spot].get("hitRatio", 0.0)
        leg = spot if spot is not None else random.choice([*self.legs, None])
        if leg in self.legs:
            self.legs[leg] += amount
            if self.legs[leg] >= LEG_HEALTH * self.session.full[self.enemy.eid]:
                self.breaks(leg)
        return amount

    def breaks(self, leg):
        """A leg is gone: the Walker goes down. There are bullets around it then."""
        del self.legs[leg]
        self.show(leg, BROKEN)
        if self.first:
            self.session.more_ammo(1)
        for place in BRICKS if self.first else self.beside():
            self.session.rewards.lay(rewards.HEAVY_AMMO, place)
        now = time.monotonic()
        if now < self.until:
            return
        self.until = now + DOWN_TIME
        self.session.combat.interrupt(self.enemy)
        self.state(DOWN)
        asyncio.get_running_loop().call_later(AGAIN_DOWN, self.stay)
        yaw = enemies.direction(self.enemy.pos, self.session.position) + ASIDE
        self.twist((yaw - self.enemy.yaw + math.pi) % math.tau - math.pi, TWISTS)
        asyncio.get_running_loop().call_later(OPENS, self.open)
        if self.first:
            self.tell(yaw)
        self.falls += 1
        asyncio.get_running_loop().call_later(DOWN_TIME, self.rise)

    @property
    def first(self):
        """It is that of the first mission."""
        return self.enemy.prefab_id == PREFAB

    def beside(self):
        """Two places next to it, on the side of the player."""
        (x, _, z), yaw = self.enemy.pos, enemies.direction(self.enemy.pos, self.session.position)
        return [(x + NEXT_TO * math.sin(yaw + turn), self.session.position[1], z + NEXT_TO * math.cos(yaw + turn)) for turn in (-0.5, 0.5)]

    def tell(self, yaw):
        """What the player hears and reads in the first mission when it goes down."""
        if not self.falls:
            self.session.show_fight(AIM)
            x, y, z = self.enemy.pos
            self.session.show_tip(prologue.CORE, (x + FRONT * math.sin(yaw), y + ABOVE, z + FRONT * math.cos(yaw)))
        self.session.hush()  # that is more important than what they are saying
        self.session.lines = []
        for line in AGAIN[self.falls % 2] if self.falls else FIRST:
            self.session.say(prologue.VOICE + line)

    def state(self, command):
        """The big gun lies still, too: it does not follow the player meanwhile."""
        for one in (self.enemy, *self.enemy.parts):
            self.session.entity_call("State.HandleFromRPC", command, {}, eid=one.eid)

    def stay(self):
        """Down once more: when it breaks off a blow for it, the client leaves the state at once and would not turn it."""
        if self.session.monsters.get(self.enemy.eid, 0) > 0 and self.busy(time.monotonic()):
            self.state(DOWN)

    def twist(self, angle, steps):
        """It turns by this angle while it falls. Said again until it stands up: the client forgets it while it breaks off a blow."""
        if self.session.monsters.get(self.enemy.eid, 0) <= 0 or time.monotonic() > self.until - 1:
            return
        if steps:
            self.enemy.yaw += angle / steps
            angle, steps = angle - angle / steps, steps - 1
        # In the state Stun it does not hear yawAngle. The other value: the client passes over one that it has already
        self.nudge = -self.nudge
        self.session.entity_call("ServerDirctionModify", self.enemy.yaw + self.nudge, eid=self.enemy.eid)
        asyncio.get_running_loop().call_later(0.1 if steps else 0.3, self.twist, angle, steps)

    def open(self):
        """The core is open, some time after the leg has gone."""
        if self.session.monsters.get(self.enemy.eid, 0) > 0 and self.core and self.spots[self.core] != OPEN:
            self.show(self.core, OPEN)

    def rise(self):
        """It stands up. Without any legs the core stays open."""
        if self.session.monsters.get(self.enemy.eid, 0) <= 0:
            return
        self.state(UP)
        if self.legs and self.core:
            self.show(self.core, SHUT)
        self.enemy.shoots = time.monotonic() + WAKES
        asyncio.get_running_loop().call_later(WAKES, self.pulse)

    def pulse(self):
        """The first thing it does again is a blast of electricity."""
        if self.session.monsters.get(self.enemy.eid, 0) > 0 and not self.busy(time.monotonic()) and PULSE in self.enemy.blows:
            self.session.combat.strike(self.enemy, PULSE, time.monotonic())

    def dies(self):
        """It must not be in the state Stun any more: that would keep it standing there."""
        if time.monotonic() < self.until:
            self.state(UP)

    def busy(self, now):
        """It is down, and neither turns nor shoots. Asked between its attacks."""
        return now < self.until
