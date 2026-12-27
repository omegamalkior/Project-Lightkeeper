"""The shields of the enemies (docs/shields.md).

Elemental shields: in many activities elites have a shield of an element. The same element breaks it fast, and
then it bursts and hurts its owner; everything else does half. It is all from a recording of The Pit but for what is marked as ours.

Tables of the client: ActivityRuleData (challengeInfoNew: which elements an activity has), GameChallengeInfoData (what these names stand for) and
DamageHPShieldData (what a hit costs, by CombatUtils.CalcDamageRateForHPShield, which the live server shared with the client)."""
import functools
import math
import random
import re
import time

import combat
import cordon
import gifts
import strikes
import weaponry

RANKS = {"Elite": 0.4, "Head": 0.182}  # MonsterPrefab.rank of who has a shield, and which share of the health it is
NAMES = {"arc": 1, "solar": 2, "void": 3}  # UConst.ElementType, for shieldType
TAGS = "Principal", "Vice"  # the first of the two elements of an activity, and the second one
WAVE = 3.0  # seconds: who comes together has the same element. That it is so is from the recording; which one the groups have is ours
WEAPON, SPELL = {False: 1, True: 2}, {False: 5, True: 6}  # DamageHPShieldData: a weapon or a skill of a player, without and with an element
SAME, OTHER = (5, 7), (6, 8)  # where the row has the rates of the health and of the shield
PLAIN = [1.0] * 11  # without that table
BURST = 0.67  # MONSTER_ELMENTAL_SHIELD_BREAK_DAMAGE_PERCENT: so much of the whole shield is what it costs him
QUIET, FILLS, EMPTY = 6.0, 3.0, 3.0  # seconds without a hit until it grows, until it is full, and how much later a broken one is back at once
STEP = 0.2  # seconds between two steps
KEY_ELEMENT, KEY_SHIELD, KEY_ON_SHIELD, KEY_BURST = 87, 89, 90, 91  # USkillLiteContextKey, for the numbers that the client shows
KEY_CAUGHT = "caught"  # between us and Session.damage: what the shield has taken


# Shinkas: nothing hurts them until their shield is broken, and only weapons can do that. The game's texts say so, and which weapon is best for which
RAPID, SPREAD, PIERCING, IMPACT = 1, 2, 3, 4  # MonsterPrefab.shinkaShieldType (UConst.ShinkaShieldTypeEnum)
SIZE = {RAPID: "ROFShield", SPREAD: "AOEShield", PIERCING: "PENShield", IMPACT: "IMPShield"}  # MonsterDifficultyConfigData: how much
ROLE = {RAPID: 1, SPREAD: 2, PIERCING: 3, IMPACT: 5}  # GunTypeData.weaponRole of these weapons
ON, BROKEN = 1, 2  # UConst.MonsterWeakSpotState
RESTS = 10.0  # SHINKA_SHIELD_CD_TM: seconds until a broken one is back
ALONE = 3  # it is for a fireteam of three: a hit of one player counts three times; ours
# The rest is ours
BEST, WORSE = 3.0, 1.0  # so much counts the damage of the right weapon, and of any other one, for the shields that go by damage
SHOTS = {True: 0.75, False: 0.25}  # piercing: what a hit on the spot takes, with the right weapon or another one
NEAR, FAR_SHARE = 8.0, 0.25  # impact: metres, and what a hit from farther away counts
LOST = {RAPID: 2.5}  # seconds without a hit until it grows again; QUIET for the others
STUNNED = 5.0  # seconds
AURA, STING = 4.0, 0.05  # metres around an Impact Shinka where it costs health all the time (its texts say so), and how much of it in a second
REACHED = 3  # drones that a shot of a spread weapon at the Shinka itself reaches
DAZED, AWAKE = 269, 270  # State.HandleFromRPC: it does not know where it is ("Lost"); from the recording, where a grenade did that


# GameplayModifierData: characters of an element do more damage, or weapons of a kind (GunTypeData.weaponRole)
SURGES = {"sys0001": ("element", 1), "sys0002": ("element", 2), "sys0003": ("element", 3),
          "sys0004": ("role", 2), "sys0005": ("role", 3), "sys0006": ("role", 1), "sys0007": ("role", 5)}
RESIST = "affixErrElementShieldResistance"  # shields lose less to another element


def number(affix, name):
    return combat.table("GameplayModifierData").get(affix, {}).get("params", {}).get(name, 0.0)


@functools.lru_cache(None)
def shinkas(race):
    return sorted(name for name in combat.table("BasePrefab/MonsterPrefab") if re.fullmatch(rf"Common_{race}_\w+_Shinka_[A-Z]{{3}}", name))


class Shield:
    def __init__(self, element, full):
        self.element, self.full, self.now, self.hit = element, full, full, 0.0


class Shinka:
    """The shield of one of them, and its spots: name (MonsterWeakSpotData) -> what is left of it."""
    def __init__(self, prefab_id, health):
        prefab = combat.table("BasePrefab/MonsterPrefab")[prefab_id]
        rows = combat.table("MonsterDifficultyConfigData").get(prefab.get("DifficultyTemplate"), {})
        self.kind = prefab["shinkaShieldType"]
        size = next(iter(rows.values()), {}).get(SIZE[self.kind], 1.0)
        self.part = size * health if self.kind in (SPREAD, IMPACT) else size
        self.spots = {name: self.part for name, spot in combat.weak_spots(prefab_id).items() if spot.get("group") in ("ROF", "PEN", "AOE")}
        self.full = self.now = self.part * (len(self.spots) if self.kind == SPREAD else 1)
        self.hit, self.broken, self.stung = 0.0, 0.0, 0.0  # when: the last hit, it broke, it hurt the player


class Shields:
    """Those of the enemies of a session."""
    def __init__(self, session):
        self.session = session
        self.on, self.shinkas, self.next = {}, {}, 0.0  # enemy -> its Shield, or Shinka; when they grow again
        self.last, self.which = -WAVE, 0  # when an enemy with a shield came last, and which of the two elements it has

    def affixes(self, whose):
        """What the enemies (monsterAffixId) or the player (surgeAffixId) have in the activity that he plays: GameplayModifierData."""
        play = self.session.strikes.gameplay
        if not play or strikes.course(play) != self.session.dungeon:
            return []
        names = cordon.perks(play) if self.session.strikes.cordon else strikes.rules(play).get("challengeInfoNew") or ()
        known = combat.table("GameChallengeInfoData")
        return [affix for name in names for affix in known.get(name, {}).get(whose, ())]

    def surge(self, how):
        """How much more damage a hit of the player does in this activity."""
        more = 0.0
        for affix in self.affixes("surgeAffixId"):
            what, which = SURGES.get(affix, (None, None))
            has = gifts.element(self.session) if what == "element" else weaponry.role({"weaponID": how}) if isinstance(how, str) else None
            if has == which:
                more += number(affix, "num_0")
        return 1.0 + more

    def kind(self, prefab_id):
        """The same enemy, but a Shinka is of one of the two kinds that the activity has now: some change them (dynShinkaType1 and 2). Another
        one of the same race has to be there; which one that is, is ours."""
        name = re.fullmatch(r"(?:Common|Wishseeker)_([A-Z][a-z]+)_\w+_Shinka_([A-Z]{3})", prefab_id)
        play = self.session.strikes.gameplay
        if not name or not play or strikes.course(play) != self.session.dungeon:
            return prefab_id
        rule = strikes.rules(play)
        wanted = [word.upper() for word in (rule.get("dynShinkaType1"), rule.get("dynShinkaType2")) if word]
        if not wanted or name[2] in wanted:
            return prefab_id
        others = [other for kind in wanted for other in shinkas(name[1]) if other.endswith(kind)]
        return others[sum(prefab_id.encode()) % len(others)] if others else prefab_id

    def elements(self):
        """Those of the activity that he plays, the first and the second: [2] or [3, 2]"""
        affixes = [affix for affix in self.affixes("monsterAffixId") if affix.endswith("Shield")]
        return [NAMES[word] for word in re.findall("arc|solar|void", affixes[0].lower())] if affixes else []

    def props(self, prefab_id, health):
        """What an enemy has that comes now, if it has a shield."""
        if found := self.session.mutated.props(prefab_id):
            return {**found, "finalValue": {"maxHP": health, "maxShield": found["maxshield"]}}
        prefab = combat.table("BasePrefab/MonsterPrefab").get(prefab_id, {})
        if prefab.get("shinkaShieldType"):
            full = Shinka(prefab_id, health).full
            return {"shield": full, "maxshield": full, "finalValue": {"maxHP": health, "maxShield": full}}
        share = RANKS.get(prefab.get("Property", {}).get("rank"))
        if not (share and prefab.get("shieldModifierAvaliable") and prefab.get("shieldEffects") and (found := self.elements())):
            return {}
        now = time.monotonic()
        if now > self.last + WAVE:
            self.which = random.randrange(2)
        self.last = now
        full = share * health
        return {"shieldType": found[self.which % len(found)], "shieldTag": TAGS[self.which % len(found)], "shield": full, "maxshield": full,
                "finalValue": {"maxHP": health, "maxShield": full}}

    def add(self, eid, prefab_id, health, props):
        """The enemy is there."""
        self.session.mutated.add(eid, props)
        if "mutatedShieldType" in props:
            return
        if combat.table("BasePrefab/MonsterPrefab").get(prefab_id, {}).get("shinkaShieldType"):
            self.shinkas[eid] = Shinka(prefab_id, health)
        elif "shieldType" in props:
            self.on[eid] = Shield(props["shieldType"], props["maxshield"])

    def remove(self, eid):
        self.on.pop(eid, None)
        self.shinkas.pop(eid, None)
        self.session.mutated.remove(eid)

    def tower_shield(self, eid, rank, tag):
        """Bulwark waves specify the element. Use scaled HP and the leader share for bosses."""
        element = NAMES.get(tag.lower())
        if not element or eid in self.on or eid in self.shinkas:
            return
        health = self.session.full[eid]
        full = health * RANKS.get(rank, RANKS["Head"])
        self.on[eid] = Shield(element, full)
        self.session.set_props(eid, {"shieldType": element, "shieldTag": TAGS[0], "shield": full, "maxshield": full,
                                     "finalValue": {"maxHP": health, "maxShield": full}})

    def catch(self, eid, amount, how, hit, tower_element=None):
        """A hit of the player costs the shield something first: what is left for the health, and what the client shows about it (or nothing).
        how: the id of the weapon, or the number of the skill."""
        if self.session.mutated.holds(eid):
            return 0.0, {}
        if eid in self.shinkas:
            return self.chip(eid, self.shinkas[eid], amount, how, hit)
        shield = self.on.get(eid)
        if not shield:
            return amount, {}
        element = tower_element
        if element is None:
            element = gifts.element(self.session, how if isinstance(how, str) else None) or 0
        rates = combat.table("DamageHPShieldData").get(str((WEAPON if isinstance(how, str) else SPELL)[element > 0]), {}).get("rate") or PLAIN
        health, rate = (rates[at] for at in (SAME if element == shield.element else OTHER))
        if element != shield.element and RESIST in self.affixes("monsterAffixId"):
            rate *= 1.0 - number(RESIST, "defRatio")
        shield.hit = time.monotonic()
        caught = min(shield.now, amount * rate)
        shown = {KEY_ELEMENT: element, KEY_SHIELD: shield.element, **({KEY_ON_SHIELD: True} if caught else {})}
        left = (amount - caught / rate) * health
        if caught:
            shield.now -= caught
            self.session.set_props(eid, {"shield": shield.now})
            if shield.now <= 0:
                self.session.perks.cracked(eid, how, same=element == shield.element)
                self.session.entity_call("Behavior.RpcNotifyShieldExplode", element == shield.element, 1.0, self.session.avatar_id.decode(), eid=eid)
                if element == shield.element:
                    shown[KEY_BURST] = BURST * shield.full * self.session.perks.bursting(how)
        return left, {**shown, KEY_CAUGHT: caught}

    # ---- Shinkas ----
    def chip(self, eid, shield, amount, how, hit):
        """The same for a Shinka. Until its shield is broken nothing reaches the health."""
        if shield.now <= 0:
            return amount, {}
        if not isinstance(how, str):
            return 0.0, {}
        best, part = weaponry.role({"weaponID": how}) == ROLE[shield.kind], hit.get(combat.KEY_HIT_PART)
        known = combat.table("MonsterWeakSpotData")
        spot = next((name for name in shield.spots if part == name or part in known[name].get("activeBoneList", ())), None)
        harm = amount * (BEST if best else WORSE)
        if shield.kind == RAPID:
            harm = ALONE
        elif shield.kind == PIERCING:
            harm = SHOTS[best] if spot else 0.0
        elif shield.kind == IMPACT:
            place = hit.get(combat.KEY_HIT_POS) or self.session.position
            harm *= 1.0 if math.dist(place, self.session.position) < NEAR else FAR_SHARE
        else:
            left = [name for name in shield.spots if shield.spots[name] > 0]
            reached = [spot] if spot in left else random.sample(left, min(len(left), REACHED)) if best and not spot else []
            for name in reached:
                shield.spots[name] = max(0.0, shield.spots[name] - harm)
                if not shield.spots[name]:
                    self.session.set_attr(eid, ["WeakSpot_weakSpotData", name, "state"], BROKEN)
            harm = shield.now - sum(shield.spots.values())
        if harm <= 0:
            return 0.0, {}
        shield.now, shield.hit = max(0.0, shield.now - harm), time.monotonic()
        self.session.set_props(eid, {"shield": shield.now})
        if shield.now <= 0:
            self.burst(eid, shield)
            if shield.kind == PIERCING:
                self.session.perks.cracked(eid, how, shinka=True)
        return 0.0, {KEY_ON_SHIELD: True, KEY_CAUGHT: amount}

    def burst(self, eid, shield):
        """It is broken: the Shinka cannot do anything for a moment, and everything hurts it."""
        shield.broken = time.monotonic()
        if shield.kind in (RAPID, PIERCING):
            for name in shield.spots:
                self.session.set_attr(eid, ["WeakSpot_weakSpotData", name, "state"], BROKEN)
        if enemy := self.session.enemies.find(eid):
            enemy.dazed = shield.broken + STUNNED
            self.session.enemies.stop(enemy, True)
        self.session.entity_call("State.HandleFromRPC", DAZED, {}, eid=eid)

    def mend(self, eid, shield, now):
        """The shield of a Shinka comes back."""
        enemy = self.session.enemies.find(eid)
        if enemy and enemy.dazed and now > enemy.dazed:
            enemy.dazed = 0.0
            self.session.entity_call("State.HandleFromRPC", AWAKE, {}, eid=eid)
        if enemy and shield.kind == IMPACT and shield.now > 0 and now > shield.stung + 1.0 and self.session.monsters.get(eid, 0) > 0:
            if math.dist(enemy.pos, self.session.position) < AURA:
                shield.stung = now
                self.session.combat.wound(enemy, STING * self.session.combat.full.get("hp", 0.0), None)
        if shield.now <= 0:
            if now < shield.broken + RESTS or self.session.monsters.get(eid, 0) <= 0:
                return
            shield.now = shield.full
            for name in shield.spots:
                shield.spots[name] = shield.part
                self.session.set_attr(eid, ["WeakSpot_weakSpotData", name, "state"], ON)
        elif shield.now < shield.full and shield.kind != SPREAD and now - shield.hit > LOST.get(shield.kind, QUIET):
            shield.now = min(shield.full, shield.now + shield.full * STEP / FILLS)
        else:
            return
        self.session.set_props(eid, {"shield": shield.now})

    def tick(self, now):
        """Shields grow again."""
        if now < self.next:
            return
        self.next = now + STEP
        for eid, shield in list(self.shinkas.items()):
            self.mend(eid, shield, now)
        for eid, shield in self.on.items():
            quiet = now - shield.hit - QUIET
            if shield.now < shield.full and quiet > (0.0 if shield.now else EMPTY):
                shield.now = min(shield.full, shield.now + shield.full * STEP / FILLS) if shield.now else shield.full
                self.session.set_props(eid, {"shield": shield.now})
