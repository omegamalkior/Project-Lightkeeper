"""Mutated Shield (Activities > Season, docs/mutated.md): operations in which the leaders and the boss have a shield that only a Light ability can
break. Which one the player has says the Light Ability Card that he has equipped, and what he has to do for it: defeat ten Cabal with a machine gun.

Tables of the client: MutatedShieldGameplayData (which shield, how much of it, and what else its owner does), MutatedShieldTagData (the kinds
of shields), MutatedShieldSkillItemData (the cards: skill, task, and what a hit takes) and TargetListenData (the tasks). No recording has it."""
import functools
import json
import math
import re
import time

import combat
import strikes

TASK = "lightcard"  # the objective of a card
# What is ours, because no table says it
OWNERS = {"MiniBoss", "Boss"}  # MonsterPrefab.rank of who has such a shield. Where nobody has one of these it is the leaders (Head)
ALONE = 3.0  # a hit of one player counts for a fireteam of three
WRONG = 0.1  # what a Light ability of another kind takes: nobody else is there who could have the right one
PATIENCE = 60.0  # seconds with the owner of a shield until the Light ability is there without the task: maybe nobody is left to defeat
REACH, AGAIN = 8.0, 0.5  # metres and seconds: whom the ability reaches when it says nothing about a hit, and how often it hits the same enemy
RAGE = 1.5  # how much harder the enemies near him hit. The table says 5, which would be death
AEGIS, HEAL, RAMPAGE = "msAegis01", "msHeal01", "msOverload01"  # GameplayModifierData; the fourth one, msCage01, is not there yet
WEAPON, ABILITY = 1, 2  # TargetListenData.condition.damageType


def params(gameplay):
    """The shield of an activity: {"shieldType", "shieldValue", "perkID"}"""
    rows = combat.table("MutatedShieldGameplayData").get(str(gameplay), {}).get("mutatedShieldParams") or [{}]
    return rows[0] if strikes.rules(gameplay).get("enableMutatedShield") else {}


def card(item):
    return combat.table("MutatedShieldSkillItemData").get(str(item), {})


def tag(skill):
    """The kind of shield that a Light ability breaks."""
    return combat.table("SkillLite/SkillInfo").get(str(skill), {}).get("mutatedShieldTag", 0)


def fits(skill, kind):
    """The harder kinds (4 to 6) need the ability of an easy one first. The hit of one player does both, which is ours."""
    return tag(skill) in (kind, combat.table("MutatedShieldTagData").get(str(kind), {}).get("baseShieldTag"))


def rank(prefab_id):
    return combat.table("BasePrefab/MonsterPrefab").get(prefab_id, {}).get("Property", {}).get("rank")


@functools.lru_cache(None)
def owners(dungeon):
    """Which ranks have such a shield in a place, by who is there (DungeonMonstersData)."""
    here = {rank(prefab) for prefab in re.findall(r"\w+", json.dumps(combat.table("DungeonMonstersData").get(str(dungeon), {})))}
    return OWNERS if OWNERS & here else {"Head"}


class Mutated:
    """The Light ability of a session's player, and the shields of his enemies."""
    def __init__(self, session):
        self.session = session
        self.on, self.hits = {}, {}  # enemy -> [what is left of the shield, all of it]; when it was hit last
        self.kept = set()  # enemies that nothing hurts for a moment (msAegis01)
        self.count, self.ready, self.since, self.next, self.turn = 0, False, 0.0, 0.0, 0
        self.told = False  # whether the task is on the screen

    @property
    def here(self):
        play = self.session.strikes.gameplay
        return params(play) if play and strikes.course(play) == self.session.dungeon else {}

    # ---- cards ----
    @property
    def item(self):
        """The card that he has equipped."""
        item = self.session.avatar.get("lightCard", 0)
        return item if self.session.avatar.get("items", {}).get(str(item)) else 0

    def login(self):
        """The properties for the login."""
        return {"SkillCard_skillCardItemID": self.item}

    def equip(self, item):
        if item and not (card(item) and self.session.avatar.get("items", {}).get(str(item))):
            return
        self.session.avatar["lightCard"] = item
        self.session.set_props(self.session.avatar_id, {"SkillCard_skillCardItemID": item})

    def begin(self):
        """He is in the activity. Without a card he gets the best one that he has."""
        self.count, self.ready, self.since = 0, False, 0.0
        if kind := self.here.get("shieldType"):
            own = [int(item) for item, number in self.session.avatar.get("items", {}).items() if number and card(item)]
            if own and not self.item:
                self.equip(max(own, key=lambda item: (fits(card(item)["skillID"], kind), card(item)["value"])))
            if self.item:
                self.tell(combat.table("ItemData").get(str(self.item), {}))

    def tell(self, item):
        """The task of the card on the left of the screen: the text of the item. None: not any more."""
        if self.told:
            self.session.set_attr(self.session.avatar_id, ["Task_taskUIControlNodes", TASK], None)
        self.told = bool(item)
        if item:
            strikes.objective(self.session, TASK, item["name"], item["desc"], self.count, self.needed)

    @property
    def needed(self):
        return combat.table("TargetListenData").get(str(card(self.item).get("targetID")), {}).get("targetValue", 1)

    def killed(self, enemy, how):
        """An enemy is dead: maybe that was the task. how: see Session.damage."""
        # A broken shield stays in on until despawn. Leave it there for aura cleanup.
        if enemy.eid in self.on:
            drop = self.here.get("dropID")
            if isinstance(drop, (str, int)) and drop:
                self.session.rewards.owner_drop(drop, enemy.pos)
        if self.ready or not self.item or not self.here:
            return
        wants = combat.table("TargetListenData").get(str(card(self.item).get("targetID")), {}).get("condition", {})
        prefab, gun = combat.table("BasePrefab/MonsterPrefab").get(enemy.prefab_id, {}), isinstance(how, str)
        weapon = combat.table("WeaponData").get(how, {}) if gun else {}
        own = combat.table("RoleData").get(self.session.characters.role, {}).get("elementType")
        if (wants.get("damageType") == (WEAPON if gun else ABILITY) and wants.get("weaponType") in (None, weapon.get("gunType"))
                and wants.get("elementType") in (None, own) and wants.get("prototype") in (None, prefab.get("prototype"))
                and wants.get("monsterType") in (None, prefab.get("Property", {}).get("race"))):
            self.count += 1
            if self.count >= self.needed:
                self.wake()
            elif self.told:
                strikes.progress(self.session, TASK, self.count, self.needed)

    def wake(self):
        """The Light ability is there, on a button of its own."""
        self.ready = True
        self.tell(None)
        strikes.skills(self.session, {"skillID": card(self.item)["skillID"], "ReplaceSkills": []}, True)

    def leave(self):
        if self.ready:
            strikes.skills(self.session, {"skillID": card(self.item)["skillID"], "ReplaceSkills": []}, False)
        self.tell(None)
        self.on.clear()
        self.kept.clear()
        self.count, self.ready = 0, False

    def remove(self, eid):
        self.on.pop(eid, None)
        self.kept.discard(eid)

    def won(self):
        """The card is used up ("Consumable"); that this happens at the end is ours."""
        if self.here and self.item:
            self.session.rewards.pay(self.item, 1)
            self.equip(self.item)

    # ---- shields ----
    def props(self, prefab_id):
        """What an enemy has that comes now."""
        here = self.here
        if not here or rank(prefab_id) not in owners(self.session.dungeon):
            return {}
        full = float(here["shieldValue"])
        return {"mutatedShieldType": here["shieldType"], "shield": full, "maxshield": full}

    def add(self, eid, props):
        if props.get("mutatedShieldType"):
            self.on[eid] = [props["shield"], props["shield"]]
            if not self.since:
                self.since = time.monotonic()
                self.session.quests.say(combat.table("MutatedShieldTagData").get(str(props["mutatedShieldType"]), {}).get("dialog"))

    def holds(self, eid):
        """Whether nothing but a Light ability hurts this enemy."""
        return eid in self.on and self.on[eid][0] > 0

    def strike(self, eid, skill):
        """A Light ability has hit an enemy."""
        now = time.monotonic()
        if not self.holds(eid) or now < self.hits.get(eid, 0.0) + AGAIN:
            return
        self.hits[eid] = now
        here, shield = self.here, self.on[eid]
        shield[0] = max(0.0, shield[0] - card(self.item).get("value", 0) * ALONE * (1.0 if fits(skill, here.get("shieldType")) else WRONG))
        self.session.set_props(eid, {"shield": shield[0]})
        self.session.log(f"mutated shield: {shield[0]:.0f} of {shield[1]:.0f} left")

    def cast(self, skill):
        """He uses his Light ability. Whoever is near is hit, whatever the client says about it later."""
        if tag(skill):
            for eid, place in list(self.session.places.items()):
                if self.holds(eid) and math.dist(place, self.session.position) < REACH:
                    self.strike(eid, skill)

    def rage(self, enemy):
        """How much harder an enemy hits."""
        places = self.session.places
        near = self.on and self.here.get("perkID") == RAMPAGE and any(
            self.holds(eid) and math.dist(places[eid], enemy.pos) < self.number("range") for eid in self.on if eid in places)
        return RAGE if near else 1.0

    def number(self, name):
        return combat.table("GameplayModifierData").get(self.here.get("perkID"), {}).get("params", {}).get(name, 0.0)

    def tick(self, now):
        """What the owners of a shield do now and then."""
        if now < self.next or not self.on or not self.here:
            return
        self.next = now + 1.0
        if not self.ready and self.item and self.since and now > self.since + PATIENCE:
            self.wake()
        owners = [eid for eid in self.on if self.holds(eid) and eid in self.session.places and self.session.monsters.get(eid, 0) > 0]
        if not owners:
            for enemy in filter(None, map(self.session.enemies.find, self.kept)):
                self.session.strikes.protect(enemy, False)
            self.kept.clear()
            return
        perk, every = self.here.get("perkID"), max(1.0, self.number("cd"))
        turn, before, self.turn = int(now // every), self.turn, int(now // every)
        if turn == before or perk not in (AEGIS, HEAL):
            return
        for enemy in self.session.enemies.alive():
            if enemy.eid not in self.kept and not any(math.dist(self.session.places[eid], enemy.pos) < self.number("range") for eid in owners):
                continue
            if perk == HEAL:
                full = self.session.full[enemy.eid]
                self.session.monsters[enemy.eid] = min(full, self.session.monsters[enemy.eid] + self.number("ratio") * full)
                self.session.set_props(enemy.eid, {"hp": self.session.monsters[enemy.eid]})
            elif enemy.eid not in self.on and (enemy.eid in self.kept or not turn % 2):
                self.session.strikes.protect(enemy, not turn % 2)
                self.kept.discard(enemy.eid) if turn % 2 else self.kept.add(enemy.eid)


class Handlers:
    """What the client asks for."""
    def cs_SkillCard__EquipSkillCard(self, eid, item, *rest):
        self.mutated.equip(int(item))

    def cs_SkillCard__UnequipSkillCard(self, eid, *rest):
        self.mutated.equip(0)
