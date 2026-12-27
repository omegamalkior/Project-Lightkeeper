"""Fishing (docs/fishing.md): at the pond in Haven, and at five more in Jiangshi and in the Red Sea Rift.

The client does almost all of it by itself: the cast, the float, reeling in, the fish on the screen (PlayerFishComponent). It wants
to know from the server at which pond the player stands, what he holds, what has bitten and when: Fish_state and its neighbours.

Tables of the client: ClanFishData (all that can be on the hook), ClanFishRodData, ClanFishBaitData, ClanFishSkillData,
ClanFishLevelData and ClanFishProgressData; DestinationMapData says which pond is where. How the live server chose is not in the
client, but many of its numbers are (ClanFishCommonData)."""
import math
import random
import time

import bounties
import combat
import gate
import rewards
import season
import strikes

# Fish_state (UConst.GuildFishState): nothing, he holds his rod, the float is in the water, something bites, he reels it in, he has it
IDLE, HOLDS, WAITS, BITES, REELS, CATCHES = 0, 1, 2, 3, 4, 6
FORM, HAND = 10014, "temporary_weapon"  # what the player is while he fishes (SkillLiteTransformData), and the slot for the rod
# What the client says about a pull at the rod (GuildFishLiftRodResult): it is on the hook; he has it; else it is gone, and the bait
# too, but not when he has pulled too early
HOOKED, CAUGHT, EARLY = (10, 11), (12, 13), 1
FAST = 1  # liftRodType: it is out of the water with the first pull
# ClanFishData.kind (GuildFishKind). COLOURED and PLAIN are entries of their own for a fish that there is already (facadeId)
FISH, COLOURED, PLAIN, THING, WEAPON, EVENT = 1, 2, 3, 100, 101, 1000
# What the abilities do, ClanFishSkillData.buffs (GuildFishSkillBuff); the client does the others
SAVES_BAIT, COLOURS, TWICE, RARITIES, SAVES_ROD, SOONER, HEAVIER, LUCKIER, FASTER = 1, 4, 5, 6, 9, 11, 13, 14, 15
# ClanFishCommonData
GIFT = {2800105: 1, 5810003: 3}  # a rod and baits to begin with
FIRST_TEN = (5808001, 5808002, {5800501: 99, 5809003: 1}, 5808004, 5808005, 5808001, 5808004, 5808005, 5808001, 5808003)
SPECIAL = 0.01  # so often it is no fish
NUDGES, PACE = (1, 3), (1.5, 2.0)  # so often the float moves before one can pull, and how many seconds each time takes
FEED, FED, MORE = 5850001, 1200, {"30": 3.69, "40": 2.46, "50": 1.83, "60": 0.198}  # for a baiting spot: what it takes, how long, what it does
AFTER_LAST = 10000, "Fishing_Level_Reward_loop"  # above the last level: a reward each time he has so much experience
# How near to the water one can fish, and the seconds until he can cast again after a catch: ours
NEAR, SHOWN = 12.0, 1.0
# Where a float can land: pond -> how high the water is, places (x, z), and how far around each. The client takes the nearest place.
# None of that is in the level scripts: for Haven it is in a recording of the live game, the others are measured
WATER = {
    1: (3.815, ((-29.95, 91.493), (-27.855, 92.999), (-24.833, 93.156), (-23.33, 92.187), (-26.388, 92.371)), 2.5),  # Haven
    2: (-5.1, ((-865.5, 311.9),), 2.5), 3: (45.4, ((-748.5, -88.0),), 1.5), 4: (-59.8, ((-928.9, 454.6),), 2.5),  # Jiangshi
    5: (-2.0, ((-329.1, -167.8),), 2.5), 6: (-11.5, ((-514.2, -302.4),), 2.5),  # the Red Sea Rift
}


def table(name=""):
    return combat.table(f"ClanFish{name}Data")


def pond_at(position):
    """The number of a pond: that of the nearest one on the map."""
    ponds = [(math.dist(place["Position"], position), place["fishPondId"]) for place in combat.table("DestinationMapData").values() if place.get("fishPondId")]
    return min(ponds, default=(0, 0))[1]


def pick(weights):
    """One of the keys of {what: weight}."""
    return random.choices([*weights], [*weights.values()])[0]


class Fishing:
    """What a session's player does at the ponds. Saved in avatar["fishing"]: his rods, what he has caught, his level and abilities."""
    def __init__(self, session):
        self.session, self.told = session, False
        self.ponds, self.pond, self.state = {}, None, IDLE  # entity id -> number of the pond; the one where he is; Fish_state
        self.fish, self.next = 0, 0.0  # what will bite; when the state changes by itself
        self.mine = None  # saved

    @property
    def saved(self):
        avatar = self.session.avatar
        if self.mine is None or self.mine is not avatar.get("fishing"):
            self.mine = avatar["fishing"] = {
                "rods": {}, "last": 0, "fish": {}, "level": 1, "xp": 0, "claimed": [], "extra": [0, 0], "album": 0, "abilities": [], "fed": {},
                "rare": {}, "rod": 0, "bait": 0, **avatar.get("fishing", {})}
        return self.mine

    def props(self):
        """From the login on."""
        saved = self.saved
        return {"Fish_fishRods": rewards.numbers(saved["rods"]), "Fish_hadFishes": rewards.numbers(saved["fish"]),
                "Fish_level": saved["level"], "Fish_exp": saved["xp"], "Fish_activeSkills": {skill: {} for skill in saved["abilities"]},
                "Fish_addLoopLevelCount": saved["extra"][0], "Fish_hadGainLoopLevelCount": saved["extra"][1],
                "Fish_hadAcquireProgressIndex": saved["album"], "Fish_nestingInfo": rewards.numbers(saved["fed"]), **self.chosen()}

    def chosen(self):
        """The rod and the bait that he took last: the client offers them again."""
        rod = self.saved["rods"].get(str(self.saved["rod"]), {"id": 0, "uid": 0})
        return {"Fish_curHoldingRodId": rod["id"], "Fish_curHoldingRodUID": rod["uid"], "Fish_curFishBaitId": self.saved["bait"]}

    # ---- the ponds ----
    def leave(self):
        """The player travels. The client drops the ponds by itself."""
        self.put_away()
        self.ponds = {}
        self.go_to(None)

    def go_to(self, pond):
        """He comes to a pond, or goes away from it: then the client offers "Fish", or does not any more."""
        if pond != self.pond:
            self.pond = pond
            self.session.set_props(self.session.avatar_id, {"Fish_inFishingPondEntityId": pond.decode() if pond else ""})

    def arrive(self):
        """The player stands in a new place."""
        if not table():
            return
        if not self.told:
            self.told = True
            self.tell_claimed(*self.saved["claimed"])
        for script in gate.game_table("SpaceData").get(str(self.session.spaceno), {}).get("serverSpaceEvents", []):
            if "Fishing" not in script:
                continue
            try:
                level = strikes.level(script)
            except OSError:
                self.session.log(f"fishing: the level script {script} is missing in runtime/levels (tools/gamedata.py makes it)")
                continue
            for key, thing in level.things.items():
                pond = thing["Type"] == "FishPondEntity" and pond_at(level.place(thing))
                if pond in WATER:
                    height, places, around = WATER[pond]
                    self.ponds[self.session.create_in_space("FishPondEntity", {
                        "belongEtsName": script, "instanceID": key, "entityKey": key, "createTime": time.time(), "rotation": list(level.turn(thing)),
                        "fishPondId": pond, "fishingPosList": [{"pos": [x, height, z], "radius": around} for x, z in places]},
                        level.place(thing))] = pond

    def tick(self, now):
        """Ten times a second."""
        if self.state == WAITS and now >= self.next:
            self.become(BITES)
        elif self.state == CATCHES and now >= self.next:
            self.become(HOLDS)
        elif self.state == IDLE and self.ponds:
            distance, pond = min((math.dist(self.session.position, (x, height, z)) - around, eid)
                                 for eid, number in self.ponds.items() for height, places, around in [WATER[number]] for x, z in places)
            if distance <= NEAR and not self.saved["last"]:
                self.session.rewards.give(Fishing={(item, None): number for item, number in GIFT.items()})
                self.saved.update(rod=self.saved["last"], bait=max(GIFT))
                self.session.set_props(self.session.avatar_id, self.chosen())
            self.go_to(pond if distance <= NEAR else None)

    # ---- his rod ----
    def add_rod(self, item):
        saved = self.saved
        saved["last"] = uid = saved["last"] + 1
        saved["rods"][str(uid)] = rod = {"id": item, "uid": uid, "time": time.time(), "durability": table("Rod")[str(item)]["durability"]}
        self.session.set_attr(self.session.avatar_id, ["Fish_fishRods", uid], rod, gate.PROP_AMAP)

    def take(self, uid, bait):
        """He takes this rod into his hands, or another one than before, or another bait."""
        session, me, saved, rod = self.session, self.session.avatar_id, self.saved, self.saved["rods"].get(str(uid))
        if self.state not in (IDLE, HOLDS) or not self.pond or not rod or not session.avatar.get("items", {}).get(str(bait)):
            return
        if self.state == IDLE or uid != saved["rod"]:
            if self.state == IDLE:
                self.own = session.slot if session.ammo else gate.NO_WEAPON
            weapon = table("Rod")[str(rod["id"])]["weaponID"]
            gun = f"{weapon}_{next(session.combat.numbers)}"
            session.set_attr(me, ["Backpack_weaponData", gun], {"weaponID": weapon, "ammoNum": 0}, gate.PROP_AMAP)
            session.set_attr(me, ["Equip_showWeaponItems", HAND], {"weaponID": weapon, "dyeColor": 0}, gate.PROP_AMAP)
            session.set_attr(me, ["Equip_weaponUid", HAND], gun)
            session.set_props(me, {"SuperAbility_transformID": FORM})
            session.entity_call("Weapon.ServerSetWeapon", HAND, True, eid=me)
            session.set_props(me, {"Weapon_usingSlot": HAND})
        saved.update(rod=uid, bait=bait)
        session.set_props(me, self.chosen())
        if self.state == IDLE:
            self.become(HOLDS)

    def put_away(self):
        """He has enough, or he has to go."""
        session, me = self.session, self.session.avatar_id
        if self.state == IDLE:
            return
        self.become(IDLE)
        session.entity_call("Weapon.ServerSetWeapon", self.own, True, eid=me)
        session.set_props(me, {"Weapon_usingSlot": self.own, "SuperAbility_transformID": 0})
        session.entity_call("SuperAbility.ExitTransformServer", FORM, {"slot": 10}, eid=me)

    def wear(self):
        """A rod lasts for so many catches. When it is worn out or there is no bait left, the client says so and asks for another one."""
        session, me, saved = self.session, self.session.avatar_id, self.saved
        uid = saved["rod"]
        rod = saved["rods"][str(uid)]
        if random.random() >= self.ability(SAVES_ROD):
            rod["durability"] -= 1
        if rod["durability"] > 0:
            session.set_attr(me, ["Fish_fishRods", uid, "durability"], rod["durability"])
        else:
            del saved["rods"][str(uid)]
            saved["rod"] = 0
            session.set_attr(me, ["Fish_fishRods", uid], None)
            session.set_props(me, self.chosen())

    def use_bait(self, caught):
        saved, rewards = self.saved, self.session.rewards
        if caught or random.random() >= self.ability(SAVES_BAIT):
            rewards.pay(saved["bait"], 1)
            rewards.tell()
        if not self.session.avatar["items"].get(str(saved["bait"])):
            saved["bait"] = 0
            self.session.set_props(self.session.avatar_id, self.chosen())

    # ---- from the cast to the catch ----
    def become(self, state):
        self.state = state
        self.session.set_props(self.session.avatar_id, {"Fish_state": state})

    def cast(self, x, y, z):
        """The float lies in the water. What will bite is settled now: the client wants to know."""
        session, me = self.session, self.session.avatar_id
        fine = bool(self.state == HOLDS and self.saved["rod"] and self.saved["bait"])
        if fine:
            self.fish, y = self.choose(), WATER[self.ponds[self.pond]][0]
            wait = random.uniform(*table()[str(self.fish)]["fishingTimeRange"])
            self.next = time.monotonic() + wait * (1 - self.ability(SOONER))
            session.set_props(me, {"Fish_curWaitFishingFishId": self.fish, "Fish_fishBitesCount": random.randint(*NUDGES),
                                   "Fish_fishBitesOneTime": random.uniform(*PACE), "Fish_curFishingPos": [x, y, z]})
            self.become(WAITS)
        session.entity_call("Fish.RespEnterFishing", fine, x, y, z, eid=me)

    def choose(self):
        """What bites. The bait and the rod say how likely each rarity is; within one, each fish of this pond has a weight."""
        saved, fishes = self.saved, table()
        count = sum(had["historyCount"] for had in saved["fish"].values())
        if count < len(FIRST_TEN):
            first = FIRST_TEN[count]
            return pick(first) if isinstance(first, dict) else first
        bait, rod = table("Bait")[str(saved["bait"])], table("Rod")[str(saved["rods"][str(saved["rod"])]["id"])]
        more, colours, here = bait.get("addFishWeights", {}), self.ability(COLOURS), self.ponds[self.pond]
        rarities, others = {}, {}
        for number, fish in fishes.items():
            weight = fish.get("fishWeight", 0) + more.get(number, 0) + (colours if fish["kind"] == COLOURED else 0)
            if here in fish.get("fishPonds", []) and weight > 0 and not self.enough(number, fish):
                group = rarities.setdefault(str(fish["rarityType"]), {}) if fish["kind"] < THING else others.setdefault(fish["kind"] >= EVENT, {})
                group[int(number)] = weight
        for event, chance in (True, bait.get("activeSpecialFishRatio", 0)), (False, SPECIAL + bait.get("specialFishRatio", 0) + self.ability(LUCKIER)):
            if others.get(event) and random.random() < chance:
                return pick(others[event])
        parts = [bait["rarityRatio"], rod["rarityRatio"], *self.buffs(RARITIES), *([MORE] if saved["fed"].get(str(here), 0) > time.time() else [])]
        chances = {rarity: max(0, sum(part.get(rarity, 0) for part in parts)) for rarity in rarities}
        return pick(rarities[pick(chances if any(chances.values()) else dict.fromkeys(rarities, 1))])

    def enough(self, number, fish):
        """Whether he has had as many of it as there are in a week, or at all."""
        week, lately, ever = self.saved["rare"].get(str(number), (0, 0, 0))
        return 0 < fish["weekLimitCount"] <= lately and week == bounties.week() or 0 < fish["limitAllCount"] <= ever

    def feed(self, pond):
        """He makes a baiting spot: for a while, rarer fish come to this pond."""
        if self.ponds.get(self.pond) == pond and self.session.rewards.spend({FEED: 1}):
            self.saved["fed"][str(pond)] = until = int(time.time()) + FED
            self.session.set_attr(self.session.avatar_id, ["Fish_nestingInfo", pond], until)
            gate.DB.save()

    def pull(self, result, how):
        """He has pulled at the rod."""
        if self.state not in (WAITS, BITES, REELS):
            return
        fish = table()[str(self.fish)]
        fast = fish["liftRodType"] == FAST or fish["rarityType"] <= self.ability(FASTER)
        if self.state == BITES and result in HOOKED and not fast:
            self.become(REELS)
        elif self.state == BITES and result in HOOKED or self.state == REELS and result in CAUGHT:
            self.catch(fish, how if isinstance(how, dict) else {})
        else:
            self.become(HOLDS)
            if result != EARLY:
                self.use_bait(False)

    def catch(self, data, how):
        session, me, saved, number = self.session, self.session.avatar_id, self.saved, self.fish
        shown = data.get("facadeId", number)  # which fish it is
        low, high = data["sizeRange"]  # in kg. Who does it well gets a bigger one: how much bigger is ours
        part = random.gauss(0.3 + 0.3 * min(1.5, how.get("score", 0) / data["standardScore"]), 0.15)
        weight = round((low + min(1.0, max(0.0, part)) * (high - low)) * (1 + self.ability(HEAVIER)), 2)
        best, several = saved["fish"].get(str(shown), {}).get("historyMaxSize"), 2 if data["kind"] < THING and random.random() < self.ability(TWICE) else 1
        self.become(CATCHES)
        self.next = time.monotonic() + SHOWN
        if data["kind"] < THING:
            had = saved["fish"].setdefault(str(shown), {"firstTime": int(time.time()), "historyCount": 0, "historyMaxSize": 0.0, "isClick": False, "hadOtherColor": False})
            had["historyCount"] += several
            had["historyMaxSize"] = max(had["historyMaxSize"], weight)
            had["hadOtherColor"] = had["hadOtherColor"] or data["kind"] == COLOURED
            session.set_attr(me, ["Fish_hadFishes", shown], had, gate.PROP_AMAP)
        session.entity_call("Fish.RespFishingSuccess", number, {
            "first": best is None, "sizeFirst": best is not None and weight > best, "size": weight, "count": several, "fishId": number,
            "fishPondId": self.ponds[self.pond]}, eid=me)
        if data["weekLimitCount"] or data["limitAllCount"]:
            week, lately, ever = saved["rare"].get(str(number), (0, 0, 0))
            saved["rare"][str(number)] = [bounties.week(), (lately if week == bounties.week() else 0) + 1, ever + 1]
        if data["kind"] == WEAPON:
            session.rewards.give(data["extraParams"])
        elif data["kind"] >= THING:
            session.rewards.give(Fishing={(int(item), None): n for item, n in (data.get("extraParams") or {}).items()})
        else:
            session.rewards.give(show=False, Fishing={(shown if data["kind"] == PLAIN else number, None): several})
        self.use_bait(True)
        self.wear()
        self.learn(data["exp"] * several)
        gate.DB.save()
        session.season.happened("FishFishingFinish", several, fishId=number, fishKind=data["kind"], fishRarity=data.get("rarityType"),
                                spaceno=session.spaceno)
        session.season.play(season.FISHING)

    def look_at(self, fish):
        """He has looked at a new fish in the notes: no red dot any more."""
        if had := self.saved["fish"].get(str(fish)):
            had["isClick"] = True
            self.session.set_attr(self.session.avatar_id, ["Fish_hadFishes", fish, "isClick"], True)

    # ---- his level ----
    def learn(self, number):
        saved, levels = self.saved, table("Level")
        saved["xp"] += number
        while saved["xp"] >= (need := levels[str(saved["level"])]["exp"] if str(saved["level"] + 1) in levels else AFTER_LAST[0]):
            saved["xp"] -= need
            if str(saved["level"] + 1) in levels:
                saved["level"] += 1
            else:
                saved["extra"][0] += 1
        self.session.set_props(self.session.avatar_id, {"Fish_exp": saved["xp"], "Fish_level": saved["level"], "Fish_addLoopLevelCount": saved["extra"][0]})
        self.session.handbook.check()

    def tell_claimed(self, *levels):
        """Which rewards he has got: a set of bits, which has a call of its own."""
        for level in levels:
            self.session.entity_call("Fish.BitsetAutoSyncFunc", "gainLevelData", level - 1, True, eid=self.session.avatar_id)

    def claim(self, level):
        """The reward of a level."""
        saved, data = self.saved, table("Level").get(str(level), {})
        if data.get("rewardID") and level <= saved["level"] and level not in saved["claimed"]:
            saved["claimed"].append(level)
            self.tell_claimed(level)
            self.session.rewards.give(data["rewardID"])

    def claim_extra(self):
        """Those above the last level."""
        added, claimed = self.saved["extra"]
        if added > claimed:
            self.saved["extra"][1] = added
            self.session.set_props(self.session.avatar_id, {"Fish_hadGainLoopLevelCount": added})
            self.session.rewards.give(*[AFTER_LAST[1]] * (added - claimed))

    # ---- his abilities ----
    def buffs(self, kind):
        """What the abilities that he has learned say about this."""
        return [buff["p"] for skill in self.saved["abilities"] for buff in table("Skill")[str(skill)]["buffs"] if buff["id"] == kind]

    def ability(self, kind):
        """Of two that do the same, the better one counts, as in the client (GetFishSkillBuffValueById)."""
        return max(self.buffs(kind), default=0)

    def learn_ability(self, skill):
        """For points that he gets with his level."""
        known, data = self.saved["abilities"], table("Skill").get(str(skill))
        if type(skill) is not int or data is None or skill in known or data.get("preId") and data["preId"] not in known:
            return
        if self.session.rewards.spend(data["consumeItems"]):
            known.append(skill)
            self.session.set_attr(self.session.avatar_id, ["Fish_activeSkills", skill], {}, gate.PROP_AMAP)
            gate.DB.save()

    def forget_abilities(self):
        """All of them, and he has his points back."""
        points = {}
        for skill in self.saved["abilities"]:
            for item, number in table("Skill")[str(skill)]["consumeItems"].items():
                points[int(item), None] = points.get((int(item), None), 0) + number
        self.saved["abilities"].clear()
        self.session.empty_map(self.session.avatar_id, "Fish_activeSkills")
        self.session.rewards.give(FishSkillReset=points)

    # ---- his fish ----
    def sell(self, fish):
        """{fish: how many}, for tokens."""
        got, fishes = {}, table()
        for number, count in fish.items() if isinstance(fish, dict) else ():
            price = (fishes.get(str(number)) or {}).get("sellItems")
            # only a fish that has a price, and a whole number of them: nothing else is taken from him, and nothing for nothing
            if not price or type(count) is not int or count <= 0:
                continue
            due = dict(got)
            for item, each in price.items():
                due[int(item), None] = due.get((int(item), None), 0) + each * count
            if self.room(due) and self.session.rewards.spend({number: count}):
                got = due
        if got:
            self.session.rewards.give(SellFish=got)
            self.session.entity_call("Fish.RespSellFishSuccess", eid=self.session.avatar_id)

    def room(self, tokens):
        """Whether he can hold all of this, {(item, None): how many}: what is over the limit of an item would be lost (rewards.add),
        and so would be what is no item that is counted."""
        owned = self.session.avatar.get("items", {})
        for (item, _), number in tokens.items():
            cls, bag, most = rewards.items().get(item, (None, None, 0))
            if cls not in rewards.WALLET and bag not in rewards.BAGS or 0 < most < owned.get(str(item), 0) + number:
                return False
        return True

    def album(self):
        """The rewards for so many kinds of fish."""
        saved, rewarded = self.saved, []
        for index, data in sorted((int(index), data) for index, data in table("Progress").items()):
            if index > saved["album"] and len(saved["fish"]) >= data["count"]:
                saved["album"] = index
                rewarded.append(data["rewardID"])
        if rewarded:
            self.session.set_props(self.session.avatar_id, {"Fish_hadAcquireProgressIndex": saved["album"]})
            self.session.rewards.give(*rewarded)


class Handlers:
    """The client's calls about the fishing, for GateSession."""
    def cs_Fish__ReqEnterFishTransform(self, eid, rod, bait, *rest):
        self.fishing.take(rod, bait)

    def cs_Fish__ReqExitFishTransform(self, eid, *rest):
        self.fishing.put_away()

    def cs_Fish__ReqEnterFishing(self, eid, x, y, z, *rest):
        self.fishing.cast(x, y, z)

    def cs_Fish__ReqNesting(self, eid, pond, *rest):
        self.fishing.feed(pond)

    def cs_Fish__ReqLiftRod(self, eid, result, how=None, *rest):
        self.fishing.pull(result, how)

    def cs_Fish__ReqSellFish(self, eid, fish, *rest):
        self.fishing.sell(fish)

    def cs_Fish__ReqClickFishRedDot(self, eid, fish, *rest):
        self.fishing.look_at(fish)

    def cs_Fish__ReqGainLevelRewards(self, eid, level, *rest):
        self.fishing.claim(level)

    def cs_Fish__ReqGainLoopLevelRewards(self, eid, *rest):
        self.fishing.claim_extra()

    def cs_Fish__ReqActiveSkill(self, eid, skill, *rest):
        self.fishing.learn_ability(skill)

    def cs_Fish__ReqSkillReset(self, eid, *rest):
        self.fishing.forget_abilities()

    def cs_Fish__ReqAcquireProgressRewards(self, eid, *rest):
        self.fishing.album()
