"""What makes a match of Shifting Gates different (docs/shifting_gates.md; TroveGameplayEventData). One thing holds for the whole match, such as
more Data from enemies. And twice something happens in all sectors for a minute: only one Transmission Terminal in each is open, there are pools of
plasma, special weapons lie there, or one sector is closed.

Where the pools, the weapons and the third terminals are is in the level script S2_New_Trove (its folder "突发事件资源", "resources of sudden
events")."""
import math
import random
import re
import time

import missions
import strikes

# For a whole match (TroveGameplayEventData, type 0). The others are about other players, or half of the map: Proliferating Echoes, Lockdown,
# Close Range Support
SPLIT, HUNTING, STREAM, AMMO, SUPER = 2, 3, 4, 5, 6
WHOLE = SPLIT, HUNTING, STREAM, AMMO, SUPER
# For a while (type 1): Danger Zone, Counterattack, Restricted Submission, Plasma Trap
DANGER, WEAPONS, ONE, PLASMA = 101, 102, 103, 104
BEGIN, LASTS = (75.0, 285.0), 60.0  # when they come, and how long they stay: seconds of the match; ours
WARNING, SEAL = 20.0, 0.05  # Danger Zone: seconds to get out, and how much of his health a second costs afterwards; ours
POOL, BURN, EVERY = 3.0, 0.05, 0.5  # Plasma: how far it reaches (ours: as far as one sees it), how much of his health it costs (ours) and how often
# (BuffInfo 1813, GapTime)
SHARE, MOVE = 0.5, 20.0  # so many of the places in a sector have a pool at the same time, and after so many seconds others do; ours
CARRY = 40.0  # seconds that he can keep a weapon; ours
ACTIVE, READY, BROKEN = 2, 0, 3  # Status_state
NOTHING = "s3127"  # a model without anything to see
# prefab in the level script (SunshinePrefabData) -> its form (SkillLiteTransformData, pickUpLiteTransformID), and what the button says (InteractData)
ARMS = {"shandianhuojiantong": ("10004", 1014), "Pe_SwordRelic": ("10005", 204), "LaserPrism": ("10009", 70),
        "raid1huojiantong(kezhudongtuichu)": ("10004", 1014)}
BLOWS = {210013: 1.0, 210014: 2.0}  # the light and the heavy blow of the sword (SkillInfo), and how much of BLOW they do. No table says it:
BLOW = 276.0  # as with the sword of the first mission (prologue.SWORD_DAMAGE); ours
SHELL = re.compile(r"([ABC])区.*外壳-")
POOLS = {"A": "火箭区陷阱", "B": "冰原区陷阱", "C": "生态区陷阱"}  # the folder with those of a sector


class Surprises:
    """Those of a match. trove: the match (trove.Trove)."""
    def __init__(self, trove):
        self.trove, self.session = trove, trove.session
        self.plan = []  # [(when, what)], time.time()
        self.kind, self.ends = None, math.inf
        self.sector = None  # the closed one
        self.there, self.pools = [], []  # entities; where plasma is
        self.form = None
        self.moves = self.hurts = 0.0  # when the pools change, when it hurts again (time.monotonic())
        self.shell, self.arms = None, {}  # what covers the weapons; entity -> key of the level script
        self.others = {}  # the same, of the fights with the Prime Anomalies (trials.py)
        self.carried, self.own, self.drop = None, None, math.inf  # the weapon he has found, the slot of his own, until when

    def begin(self, start):
        """start: time.time() of the first second of the match."""
        self.plan = [(start + after, kind) for after, kind in zip(BEGIN, random.sample((DANGER, WEAPONS, ONE, PLASMA), len(BEGIN)))]
        if self.trove.event == SUPER:
            self.quicken(2.0)

    def quicken(self, times):
        """How fast his Super comes back: the client counts by itself."""
        for kind, slot in self.session.abilities.known.get("Slot_slotData", {}).items():
            if self.session.abilities.place(slot["skillID"]) == "superAbility":
                rate = slot["rateData"]["base"]["rate"] * times
                self.session.abilities.set("Slot_slotData", kind, "rateData", value={"base": {"rate": rate, "endTime": -1.0}})

    def finish(self):
        self.plan = []
        if self.trove.event == SUPER:
            self.quicken(1.0)
        self.over()
        self.put_down()

    def tick(self, now):
        """now: time.monotonic()"""
        if self.plan and time.time() >= self.plan[0][0]:
            self.come(self.plan.pop(0)[1])
        if self.kind and time.time() >= self.ends:
            self.over()
        if self.carried and now >= self.drop:
            self.put_down()
        if self.kind == PLASMA:
            if now >= self.moves:
                self.spill(now)
            if now >= self.hurts and any(self.trove.near(spot, POOL) for spot in self.pools):
                self.hurt(now + EVERY, BURN)
        elif self.kind == DANGER and self.trove.sector == self.sector and time.time() > self.ends - LASTS + WARNING and now >= self.hurts:
            self.hurt(now + 1.0, SEAL)

    def hurt(self, again, share):
        self.hurts, full = again, self.session.combat.full
        self.session.combat.wound(None, share * (full.get("hp", 0.0) + full.get("shield", 0.0)), None)

    def come(self, kind):
        self.over()
        self.kind, self.ends = kind, time.time() + LASTS
        self.session.log(f"shifting gates: event {kind}")
        self.session.set_props(self.trove.data, {"dungeonEventID": kind})
        if kind == DANGER:
            self.sector = random.choice("ABC")
            self.session.set_props(self.trove.data, {"destructArea": self.trove.SECTORS[self.sector]})
        elif kind == ONE:
            self.trove.banks(third=True)
        self.arrive()

    def over(self):
        """Everything is as before."""
        kind, self.kind, self.ends = self.kind, None, math.inf
        self.clear()
        self.sector = None
        if kind and self.trove.data:
            self.session.set_props(self.trove.data, {"dungeonEventID": 0, **({"destructArea": 0} if kind == DANGER else {})})
            if kind == ONE:
                self.trove.banks(third=False)

    def clear(self):
        for eid in [*self.there, *self.arms]:
            if eid != self.carried:
                self.session.remove_entity(eid)
        self.there, self.pools, self.shell, self.arms = [], [], None, {}

    def arrive(self):
        """He comes into a sector, or something begins: what of it is in this one."""
        self.clear()
        if self.kind == PLASMA:
            self.spill(time.monotonic())
        elif self.kind == WEAPONS:
            self.supply()
        elif self.kind == DANGER:
            for name in self.trove.things:
                if name and name.startswith("关闭") and self.closed(name[2:]):
                    self.there.append(self.trove.make(name))

    def closed(self, way):
        """way: "A1-B1", as in the names of the gates. Nobody can go into the closed sector any more."""
        return self.kind == DANGER and way.rstrip(")")[-2:-1] == self.sector

    # ---- plasma ----
    def spill(self, now):
        self.clear()
        self.moves = now + MOVE
        things = missions.script(self.trove.place)
        places = [key for key, thing in things.items() if thing["Type"] == "BuffAreaMachine"
                  and things.get(thing["Edit"].get("parent"), {}).get("Edit", {}).get("editName") == POOLS[self.trove.sector]]
        far = [key for key in places if not self.trove.near(missions.place(things[key]), POOL + 2.0)]  # none appears under his feet
        for key in random.sample(far, min(len(far), int(len(places) * SHARE))):
            known = things[key]["Property"]
            self.there.append(self.session.create_in_space("BuffAreaMachine", {
                **missions.ids(things, key), "Status_state": ACTIVE,
                **{name: known[name] for name in ("charid", "effectID", "buffID", "duration", "startPointScale", "endPointScale") if name in known}},
                missions.place(things[key])))
            self.pools.append(tuple(missions.place(things[key])))

    # ---- weapons ----
    def supply(self):
        """Three weapons under a cover, at one of three places."""
        things = missions.script(self.trove.place)
        key = random.choice([key for key, thing in things.items() if thing["Type"] == "Destructible"
                             and (name := SHELL.match(thing["Edit"].get("editName") or "")) and name[1] == self.trove.sector])
        known = things[key]["Property"]
        self.shell = self.put(things, key, charid=NOTHING, Status_state=READY, maxhp=100.0, hp=100.0, camp=3,
                              **{name: known[name] for name in ("shapeType", "shapeArgs", "shapeOffset") if name in known})
        self.there.append(self.shell)
        for child, thing in things.items():
            if thing["Edit"].get("parent") == key:
                if thing["Type"] == "InteractWeaponEntity":
                    self.arms[self.weapon(things, child, False)] = child
                else:
                    self.there.append(self.put(things, child))

    def put(self, things, key, **props):
        return self.session.create_in_space(things[key]["Type"], {**missions.ids(things, key), **props}, missions.place(things[key]))

    def weapon(self, things, key, free):
        """free: whether he can take it."""
        prefab = things[key]["PrefabID"]
        form, number = ARMS[prefab]
        return self.put(things, key, sunshinePrefabID=prefab, **(strikes.usable(number, 0, None, pickUpLiteTransformID=int(form)) if free else {}))

    def hit(self, eid):
        """Whether the player has hit the cover. Then it is gone."""
        if eid != self.shell or not eid:
            return False
        self.shell, things = None, missions.script(self.trove.place)
        self.session.set_props(eid, {"hp": 0.0, "Status_state": BROKEN})
        arms, self.arms = self.arms, {}
        for eid, key in arms.items():
            self.session.remove_entity(eid)
            self.arms[self.weapon(things, key, True)] = key
        return True

    def lay(self, key):
        """A weapon of the fight with a boss lies there. key: of the level script."""
        self.others[self.weapon(missions.script(self.trove.place), key, True)] = key

    def tidy(self):
        """That fight is over."""
        for eid in self.others:
            if eid != self.carried:
                self.session.remove_entity(eid)
        self.others = {}

    def use(self, eid):
        """He takes one."""
        if not (eid in self.arms and not self.shell or eid in self.others) or self.carried:
            return
        key, things = self.arms.get(eid) or self.others[eid], missions.script(self.trove.place)
        form = ARMS[things[key]["PrefabID"]][0]
        self.own = strikes.arm(self.session, form, eid, {"belongEtsName": things[key]["script"], "entityType": "InteractWeaponEntity",
                                                    "entityKey": key}, loaded=True)
        if self.own:
            self.carried, self.form, self.drop = eid, form, time.monotonic() + CARRY
            self.session.set_props(eid, {"visible": False})

    def put_down(self):
        """He has his own weapon in his hands again."""
        if self.carried:
            eid, self.carried, self.drop = self.carried, None, math.inf
            strikes.disarm(self.session, self.form, self.own)
            self.arms.pop(eid, None)
            self.others.pop(eid, None)
            self.session.remove_entity(eid)
