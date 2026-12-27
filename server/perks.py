"""What the perks of weapons do in a fight (docs/upgrades.md).

What a perk does is from its text (PerkItemData.perkDesc, or perkBaseDesc where the text is missing), and so are the numbers (descParam: num_0 and so
on); its enhanced form ("101et1") has others. The server has those that change the damage, the magazine or the reserve. What makes a weapon steadier
or its reload faster is the client's part.

Ours: that everything which makes a hit stronger is added up, and all that OURS says."""
import collections
import math
import random
import re
import time

import combat

NEVER, FOREVER = -math.inf, math.inf
KILL, PRECISE_KILL, ANY_KILL, CLOSE_KILL, SAME_KILL = "kill", "precise kill", "any kill", "close kill", "kill of who was hit"
HIT, PRECISE_HIT, BODY_HIT, CLOSE_HIT, DIRECT_HIT = "hit", "precise hit", "body hit", "close hit", "direct hit"
HURT, MENDED, PACED = "hurt", "mended", "precise hit, with a pause"
ALL, PRECISE, DIRECT, BLAST = "all", "precise", "direct", "blast"
# OURS: seconds for what the texts call "temporarily", "a short time" or "rapid"; until a fight is over; how much of his health in how many seconds
# is "a large amount"; hits until Target Lock is at its most; seconds without a shot until Eager Aspirant is; how far a ricochet flies; chances of
# Bullseye Rebate; seconds without a step until he stands still; how many enemies near him surround him; and from its text, how many seconds
# ctaw05s03_02 lasts
SHORT, RAPID, FIGHT, LARGE, LOCK, EAGER, RICOCHET, REBATE = 5.0, 1.5, 6.0, (0.3, 3.0), 10, 10.0, 12.0, (0.05, 0.25)
STANDS, CROWD, SPOTTED = 0.5, 3, 6.0
# Perks that get stronger when something happens: perk -> (what, how much for each time, how often at most, for how many seconds, for which hits).
# A text is one of its numbers. RELOAD: until the weapon is reloaded or put away; LIFE: until he dies
RELOAD, LIFE = "reload", "life"
GROWS = {
    "101": (KILL, "num_0", "num_1", SHORT, ALL),  # Rampage
    "215": (ANY_KILL, "num_0", "num_1", FOREVER, ALL),  # Flash Mob
    "226": (KILL, "num_0", "num_1", FOREVER, ALL),
    "640": (ANY_KILL, "num_0", 1, "num_1", ALL),  # United Front
    "137": (KILL, "num_0", 1, "num_1", ALL),  # Swashbuckler; for the blows see killed
    "642": (KILL, "num_0", 1, 6.0, ALL),  # Boondock Saint
    "608": (KILL, "num_0", "num_1", LIFE, ALL),  # Black Body
    "641": (PRECISE_KILL, "num_0", 1, "num_1", ALL),  # Deathbed Expiation
    "220": (PRECISE_KILL, "num_0", "num_3", "num_2", PRECISE),  # Shiver
    "217": (KILL, "num_0", "num_2", "num_1", ALL),  # Reincarnation
    "601": (KILL, "num_0", 1, "num_2", ALL),  # Assassin's Blade
    "268": (KILL, "num_0", 5, "num_1", ALL),  # Hyperaemia
    "165": (KILL, "num_0", "num_1", RELOAD, ALL),  # Killing Tally
    "612": (ANY_KILL, "num_0", "num_1", "num_2", ALL),  # All Comers Welcome
    "658": (CLOSE_KILL, "num_0", "num_1", "num_2", ALL),  # A Step Further
    "386": (SAME_KILL, "num_1", "num_2", 6.0, ALL),  # Dodge This
    "e214": (KILL, "num_0", "num_2", "num_1", ALL),  # Tex Fever
    "646": (HURT, "num_0", 1, "num_1", ALL),  # Last Stand
    "638": (MENDED, "num_0", 1, "num_1", ALL),  # Adrenaline
    "288": (CLOSE_HIT, "num_0", "num_2", RAPID, ALL),  # Blessed Assurance
    "310": (PRECISE_HIT, "num_1", "num_2", "num_0", PRECISE),  # Searing Mark
    "804": (PRECISE_HIT, "num_1", 3, 5.0, PRECISE),  # Bloom
    "151": (BODY_HIT, "num_0", 1, SHORT, PRECISE),  # Headseeker
    "328": (DIRECT_HIT, "num_0", 1, "num_1", DIRECT),  # Piety
    "315": (DIRECT_HIT, "num_0", "num_2", RELOAD, BLAST),  # Splash Feast
    "603": (HIT, "num_0", "num_1", RAPID, ALL),  # Whirlwind Blade
    # From the Chinese texts
    "291": (ANY_KILL, "num_0", "num_2", "num_3", ALL),
    "389": (KILL, None, "num_1", 8.0, ALL),  # each time half as much more: see stronger
    "173": (PACED, "num_0", "num_1", SHORT, PRECISE),  # see struck
}
SUFFIX = re.compile(r"(et1|resonance\d*)$")


def numbers(perk):
    """{num_0: 0.25} for "25%"."""
    found = {}
    for name, text in (combat.table("PerkItemData").get(perk, {}).get("descParam") or {}).items():
        if match := re.fullmatch(r"([\d.]+)(%?)", str(text)):
            found[name] = float(match[1]) / (100 if match[2] else 1)
    return found


def perks(weapon):
    """{perk: its numbers} of a weapon of the backpack."""
    found, levels = {}, weapon.get("perkLevel") or []
    names = [*weapon.get("perkList", ()), weapon.get("masterWorkPerk"), weapon.get("fixPerk")]
    for number, perk in enumerate(names):
        if (perk or "").startswith("ctaw"):  # that of the catalyst: the weapon names it even if he has not unlocked it. See Perks.of
            continue
        if number < len(levels) and levels[number] and f"{perk}et1" in combat.table("PerkItemData"):
            perk = f"{perk}et1"
        if perk:
            found[SUFFIX.sub("", perk)] = numbers(perk)
    return found


class Perks:
    """Those of the weapons that a session's player has with him."""
    def __init__(self, session):
        self.session = session
        self.known = {}  # uid -> (what it was made from, its perks)
        self.reset()

    def reset(self):
        """He comes to another place."""
        self.grown = {}  # (uid, perk) -> [how often, until when]
        self.until = {}  # (uid, perk) -> until when something holds
        self.loads = collections.defaultdict(collections.Counter)  # uid -> what has happened with this magazine
        self.gifts = {}  # (uid, perk) -> more damage until the next reload
        self.kills = collections.defaultdict(list)  # uid -> when it has killed
        self.stowed, self.loaded = {}, {}  # uid -> since when it is away; when it was reloaded
        self.drawn = NEVER  # since when he has the one in his hands
        self.fight = self.calm = self.last = NEVER  # since when he fights; when he was hurt last; when anything happened in the fight
        self.wounds, self.marks = [], {}  # [(when, share of his health)]; enemy -> {uid: when a weapon has hit it}
        self.shot, self.same, self.shots = True, [None, 0], 0  # whether the last shot has hit; who was hit how often in a row; how many shots
        self.precise, self.targets = [], {}  # times of precise hits; enemy -> when it was hit
        self.many, self.before = 1, 0  # how many enemies the bullet has hit, and the one before
        self.eager, self.fired, self.shield = 0.0, time.monotonic(), []  # for Eager Aspirant; his last shot; how often Disturbance still helps
        self.heavy, self.charged, self.landed = False, False, False  # the hit is a heavy blow; the last of those was charged; and has hit
        self.stored, self.power, self.blows = collections.Counter(), 0, collections.Counter()  # uid -> light hits; those in this blow; charged ones
        self.open = {}  # enemy -> (until when everything hurts it more, by how much)

    # ---- which there are ----
    def of(self, uid):
        weapon = self.session.weapons.get(uid) if self.usable else None
        if not weapon:
            return {}
        nodes = self.session.catalysts.perks(weapon["weaponID"])
        made = repr((weapon.get("perkList"), weapon.get("perkLevel"), weapon.get("masterWorkPerk"), weapon.get("fixPerk"), nodes))
        if self.known.get(uid, ("",))[0] != made:
            self.known[uid] = made, {**perks(weapon), **{node: numbers(node) for node in nodes}}
        return self.known[uid][1]

    @property
    def usable(self):
        """In Bulwark Ops everybody is the same."""
        return not self.session.beginner and not self.session.bulwark.data

    @property
    def all(self):
        """The weapons that he has with him: [(uid, its perks)]"""
        return [(ammo[0], self.of(ammo[0])) for ammo in self.session.ammo.values()]

    @property
    def hand(self):
        ammo = self.session.ammo.get(self.session.slot)
        return ammo and ammo[0]

    # ---- numbers ----
    def grow(self, uid, perk, by=1):
        """Something has happened that this perk waits for."""
        n, now = self.of(uid)[perk], time.monotonic()
        _, _, most, lasts, _ = GROWS[perk]
        stacks, until = self.grown.get((uid, perk), (0, NEVER))
        lasts = n.get(lasts, SHORT) if lasts not in (RELOAD, LIFE) and isinstance(lasts, str) else lasts
        self.grown[uid, perk] = [min(int(n.get(most, 1) if isinstance(most, str) else most), (stacks if until > now else 0) + by),
                                 now + lasts if not isinstance(lasts, str) else FOREVER]
        return self.grown[uid, perk][0]

    def happened(self, what, uid=None):
        """uid: only the perks of this weapon."""
        for one, known in self.all:
            for perk in known:
                if perk in GROWS and GROWS[perk][0] == what and uid in (None, one):
                    self.grow(one, perk)

    def life(self):
        combat_ = self.session.combat
        return combat_.life.get("hp", 0.0) / max(1.0, combat_.full.get("hp", 1.0))

    def size(self, uid):
        return next((max(1, combat.magazine(ammo[1])[0]) for ammo in self.session.ammo.values() if ammo[0] == uid), 1)

    def left(self, uid):
        """How many bullets are in it."""
        return next((ammo[2] for ammo in self.session.ammo.values() if ammo[0] == uid), 0)

    # ---- how much harder a hit is ----
    def stronger(self, monster, enemy, weak, blast, away):
        """away: how far the hit is from him, in metres."""
        uid, now = self.hand, time.monotonic()
        known = self.of(uid)
        if not known:
            return 1.0
        session, more, n = self.session, 0.0, known.get
        health = session.monsters.get(monster, 0.0) / max(1.0, session.full.get(monster, 1.0))
        size, left, load = self.size(uid), self.left(uid), self.loads[uid]
        top, tier = left >= size / 2, combat.table("BasePrefab/MonsterPrefab").get(enemy.prefab_id, {}).get("numericTier", 1)
        lower = 1.0 - min(1.0, left / max(1.0, size / 2))  # 0 at half of the magazine, 1 with the last bullet
        for perk in known.keys() & GROWS.keys():
            stacks, until = self.grown.get((uid, perk), (0, NEVER))
            _, share, _, _, kind = GROWS[perk]
            if until > now and (kind == ALL or kind == (BLAST if blast else DIRECT) or kind == PRECISE and weak):
                more += stacks * (known["ctaw06s02_01"]["num_1"] if perk == "e214" and "ctaw06s02_01" in known else known[perk].get(share, 0.0))
        for perk in known:
            more += self.gifts.get((uid, perk), 0.0)
        # what the enemy is like
        if p := n("643"):  # Hound the Broken
            more += p["num_0"] * (health < 0.5)
        if p := n("397"):  # Beast Trap
            more += p["num_0"] * (health < 0.6)
        if p := n("395"):  # Barb
            more += p["num_0"] if health > 0.5 else p["num_1"]
        if p := n("322"):  # Annihilation
            more += p["num_0"] * (1.0 - health)
        if p := n("648"):  # Deadly Warrant
            more += p["num_0"] if tier <= 2 else p["num_1"] * weak
        if p := n("196"):  # Vorpal Weapon
            more += p["num_0"] * (tier > 2)
        if (p := n("393")) and load["on", monster] >= p["num_0"] * size:
            more += p["num_1"]
        if p := n("e210"):  # Sigmund's Bane
            more += p["num_0"] * (tier >= 2 and not blast)
        # how far he is away
        if p := n("645"):  # Hand-to-Hand
            more += p["num_0"] * (not weak and away <= combat.NEAR)
        if p := n("647"):  # Nito-ryu
            more += p["num_0"] * (not weak and away <= combat.NEAR) + p["num_1"] * (weak and away > combat.NEAR)
        if p := n("283"):  # Point-Blank
            more += (p["num_0"] - 1.0) * max(0.0, 1.0 - away / combat.NEAR)
        if p := n("163"):  # Surrounded
            more += p["num_1"] * (len(session.nine.gifts.near(session.position, combat.NEAR)) >= p["num_0"])
        # how he is
        if p := n("644"):  # Yin & Yang
            more += p["num_0"] * (self.life() > 0.5)
        if p := n("203"):  # Frenzy
            more += p["num_1"] * (now - self.last < FIGHT and now - self.fight >= p["num_0"])
        if p := n("284"):  # Shellfire Respite
            more += p["num_2"] * max(0.0, min(p["num_3"], (now - max(self.calm, self.fight) - p["num_0"]) // p["num_1"]))
        if p := n("323"):  # Fraternity: alone, everybody is alive
            more += p["num_0"]
        if (p := n("635")) and combat.table("WeaponData").get(session.weapons[uid]["weaponID"], {}).get("elementType") == (
                combat.table("RoleData").get(session.characters.role, {}).get("elementType")):  # Conjugation
            more += p["num_0"]
        if p := n("611"):  # Eager Aspirant
            more += p["num_0"] * self.eager
        if (p := n("613")) and weak and session.emanare.place is not None and now - session.emanare.since >= STANDS:
            more += p["num_1"]
        if (p := n("373")) and blast:
            more += p["num_0"] if self.life() > 0.6 else p["num_2"]
        if p := n("605"):  # En Garde
            more += p["num_1"] * (now - self.drawn < p["num_0"])
        # catalysts of exotic weapons
        if p := n("ctaw04s02"):
            more += p["num_1"] * (len(session.nine.gifts.near(session.position, combat.NEAR)) >= CROWD)
        if p := n("ctaw04s03_01"):
            more += p["num_0"] * load["shot follows"]
        if (p := n("ctaw05s03_02")) and weak and self.until.get((uid, "ctaw05s03_02", monster), NEVER) > now:
            more += p["num_1"]
        if p := n("ctaw08s04_01"):
            more += p["num_0"] * top
        if (p := n("ctaw10s01_01")) and self.matches(monster):
            more += p["num_0"]
        if (p := n("ctaw12s02_02")) and self.heavy and self.charged:
            more += p["num_0"] * (1.0 - health)
        if (p := n("ctaw14s01_01")) and not blast:
            more += p["num_0"]
        if p := n("ctaw15s01"):
            more += p["num_1"] * (away <= p["num_0"])
        if (p := n("ctaw15s02_02") or n("ctaw15s02_01")) and blast:
            more += p["num_0"] * (load["on", monster] > 0)
        if (p := n("ctaw16s05_02") or n("ctaw16s05_01")) and self.same[0] == monster:
            more += p["num_0"] * min(LOCK, self.same[1]) / LOCK
        if p := n("ctaw01s02"):
            more += p["num_4"] * load["shot unstable"]
        if (p := n("ctaw03s02_02") or n("ctaw03s02")) and not blast:
            more += p.get("num_1", p["num_0"]) * load["rest"]
        # swords
        blow = self.heavy and self.charged
        if (p := n("287")) and self.heavy:
            more += p["num_0"] * (health < 0.5)
        if (p := n("309")) and blow:  # every other one
            more += p["num_0"] * ((self.blows[uid] - self.landed) % 2)
        for perk in ("286", "629"):
            if (p := n(perk)) and blow:
                more += p["num_0" if perk == "286" else "num_1"] * min(self.power, p["num_1" if perk == "286" else "num_2"])
        if (p := n("329")) and self.until.get((uid, "329"), NEVER) > now:
            more += p["num_0"]
        if (p := n("331")) and not self.heavy and self.until.get((uid, "331"), NEVER) > now:
            more += p["num_1"]
        if (p := n("e212")) and not self.heavy and self.until.get((uid, "e212"), NEVER) > now:
            more += p["num_2"] if self.until.get((uid, "e212 kill"), NEVER) > now else p["num_0"]
        # the magazine
        if (p := n("389")) and (grown := self.grown.get((uid, "389"), (0, NEVER)))[1] > now:
            more += p["num_0"] * (2.0 - 0.5 ** (grown[0] - 1))
        if (p := n("311")) and weak and load["shot armed"]:
            more += p["num_3" if load["shot armed"] == 2 else "num_4"] - 1.0
        if p := n("114"):  # High-Impact Reserves
            more += p["num_0"] * lower
        if p := n("296"):  # Fire Rush
            more += p["num_0"] * lower
        if p := n("390"):  # Horror's Metabolism
            more += weak * (p["num_0"] - (p["num_0"] - p["num_1"]) * lower)
        if p := n("305"):  # Causal Interference
            more += 0.0 if top else p["num_0"] * min(p["num_1"], load["top kills"])
        if p := n("273"):  # Vicious Surge
            more += 0.0 if top else weak * p["num_0"] * min(p["num_1"], load["top precise"])
        if p := n("637"):  # Restock; a kill is worth a tenth of the magazine
            more += p["num_0"] * (uid in self.loaded and left >= size * (0.5 - 0.1 * load["kills"]))
        if p := n("385"):  # Farsighted Magazine
            more += (p["num_0"] if top or load["top kills"] else p["num_1"]) * (uid in self.loaded)
        if p := n("185"):  # Dharana
            more += p["num_0"] * (load["shots"] == 1 and uid in self.loaded)
        if p := n("193"):  # Reservoir Burst
            more += p["num_0"] * (load["shots"] <= 3)
        if p := n("308"):  # Antecedent
            more += weak * (p["num_0"] * (load["shots"] == 1) + p["num_1"] * (left == 0 and load["first precise"] > 0))
        if (p := n("310")) and left == 0 and weak:  # Searing Mark: the last bullet
            stacks, until = self.grown.get((uid, "310"), (0, NEVER))
            more += p["num_3"] * stacks / p["num_2"] * (until > now)
        if p := n("213"):  # Syncopation
            more += (p["num_0"] - 1.0) * (self.shots % 4 == 0)
        if p := n("387"):  # 'Til the End
            more += p["num_0"] * min(p["num_1"], load["no kill"])
        if p := n("388"):  # Decimal System
            more += p["num_1"] * min(5, int((1 - left / size) / p["num_0"] + 1e-6) + 2 * load["kills"])
        if p := n("631"):  # Clepsydra
            more += p["num_0"] * load["precise"] / max(1, load["hits"])
        if p := n("319"):  # Karmic Reward
            more += p["num_1"] * load["karma"]
        if p := n("317"):  # Infernal Explosion
            more += p["num_0"] * (blast and self.same[0] == monster and self.same[1] > 0)
        # Focused Fury, One For All, Kill Clip, Multikill Clip, Defiant Blood
        for perk, share in (("209", "num_0"), ("197", "num_0"), ("103", "num_0"), ("134", "num_0"), ("614", "num_1")):
            if (p := n(perk)) and self.until.get((uid, perk), NEVER) > now:
                more += p[share] * (min(3, load["reloaded kills"]) / 3 if perk == "134" else 1.0)
        if (p := n("306")) and self.until.get((uid, "306"), NEVER) > now and load["memory"] > 0:  # Muscle Memory
            more += p["num_2"]
        if (p := n("642")) and self.until.get((uid, "642"), NEVER) > now and weak:  # Boondock Saint
            more += p["num_1"]
        # explosions
        if (p := n("327")) and self.before > 1:  # Jack-of-All-Trades
            more += p["num_0"]
        if (p := n("316")) and blast:  # Polyploidy
            more += p["num_0"] if self.many == 1 else p["num_1"]
        if (p := n("374")) and blast:  # Groundbreaking
            more += p["num_0"] * min(3, self.before) / 3
        # always
        for perk, share in (("396", "num_1"), ("623", "num_0"), ("205", "num_2")):  # Polymer Chamber, Spinosaurus Shots, Lasting Impression
            if p := n(perk):
                more += p.get(share, 0.0)
        if p := n("649"):  # Meat Grinder
            more += -p["num_0"] if weak else p["num_1"]
        if (p := n("271")) and not blast:  # Ablation Shell
            more += p["num_1"]
        if (p := n("609")) and load["double"]:  # Time Marches On
            more += p["num_2"] - 1.0
        for other, theirs in self.all:  # Emboldening Support: for the others, the emptier this one is
            if (p := theirs.get("617")) and other != uid:
                ammo = next(ammo for ammo in session.ammo.values() if ammo[0] == other)
                more += p["num_0"] * (1.0 - min(1.0, (ammo[2] + ammo[3]) / max(1, sum(combat.magazine(ammo[1])))))
        # Voodoo Doll, and one that makes a body shot the more like a precise one the emptier the magazine is
        like = 1.0 if (p := n("616")) and health < p["num_0"] else 1.0 - min(1.0, left / size) if "628" in known else 0.0
        if like and not weak and not blast:
            more += like * (1.0 + more) * (combat.weapon(session.weapons[uid]["weaponID"])[1].get("hitRatio", 1.0) - 1.0)
        return max(0.0, 1.0 + more)

    # ---- what happens ----
    def fire(self, slot):
        """A shot. The magazine still has the bullet."""
        now, (uid, _, left, _) = time.monotonic(), self.session.ammo[slot]
        known, load = self.of(uid), self.loads[uid]
        if load["shots"] and not self.shot:
            self.same = [None, 0]
            self.gifts.pop((uid, "344"), None)
            if (p := known.get("182")) and random.random() < p["num_0"]:  # Mulligan
                self.load(slot, 1, free=True)
            load["row"] = 0
            if (p := known.get("295")) and load["precise before"] and random.random() < p["num_0"]:  # it has missed; for a body shot see struck
                self.load(slot, 1, free=True)
        load["precise before"], load["precise now"] = load["precise now"], 0
        load["shot armed"] = load["armed"] if load["until"] > now else 0  # the same for everybody whom this bullet hits
        if load["shots"] and not load["shot kills"]:
            load["no kill"] += 1
        elif load["shots"]:
            load["no kill"] = 0
        load["shot kills"] = 0
        self.eager = max(0.0, min(1.0, self.eager + max(0.0, now - self.fired - 0.5) / EAGER) - 0.1)
        pause = max(0.0, now - max(self.fired, self.loaded.get(uid, NEVER)) - 0.5)  # without a shot
        self.shot, self.fired, self.shots = False, now, self.shots + 1
        self.before, self.many = self.many, 1
        load["shots"] += 1
        load["shot follows"], load["follows"] = load["follows"], 0
        load["shot unstable"] = int(left - 1 < self.size(uid) / 2 and load["energy"] > 0)
        load["energy"] -= load["shot unstable"]
        load["rest"] = min(1.0, load["rest"] + pause / known["ctaw03s02"]["num_0"]) if "ctaw03s02" in known else 0
        load["double"] = 0
        if (p := known.get("609")) and left > p["num_1"] and random.random() < p["num_0"]:
            load["double"] = 1
            self.session.ammo[slot][2] -= int(p["num_1"]) - 1

    def struck(self, monster, enemy, weak, blast, away, amount):
        """A hit of the weapon in his hands, after its damage."""
        uid, now = self.hand, time.monotonic()
        self.fought(now)
        known, load, first = self.of(uid), self.loads[uid], not self.shot  # of a shot with many bullets only the first one counts
        if not known:
            return
        self.shot = True
        self.marks.setdefault(monster, {})[uid] = now
        slot, size = self.session.slot, self.size(uid)
        if first:
            load["hits"] += 1
            load["precise"] += weak
            load["precise now"] = int(weak)
            if (p := known.get("295")) and load["precise before"] and not weak and random.random() < p["num_0"]:
                self.load(slot, 1, free=True)
            load["on", monster] += 1
            load["top precise"] += weak and self.left(uid) >= size / 2
            load["first precise"] += weak and load["shots"] == 1
            load["focus"] += weak
            self.same = [monster, self.same[1] + 1 if self.same[0] == monster else 1]
            if (p := known.get("319")) and self.same[1] >= p["num_0"]:
                load["karma"] = 1
            if load["memory"]:
                load["memory"] -= 1
            for what, true in ((HIT, True), (PRECISE_HIT, weak), (BODY_HIT, not weak), (CLOSE_HIT, away <= combat.NEAR), (DIRECT_HIT, not blast)):
                if true:
                    self.happened(what, uid)
            self.targets[monster] = now
            if (p := known.get("173")) and weak and (  # after the last time it takes a while until it begins again
                    self.grown.get((uid, "173"), (0, NEVER))[1] > now or now >= self.until.get((uid, "173"), NEVER)):
                self.grow(uid, "173")
                self.until[uid, "173"] = self.grown[uid, "173"][1] + p["num_2"]
            if "ctaw04s03_01" in known and self.session.monsters.get(monster, 0) > 0:
                load["follows"] = 1
            load["aimed"] = 0 if not weak else load["aimed"] + 1 if self.same[1] > 1 else 1
            if (p := known.get("ctaw05s03_02")) and load["aimed"] >= p["num_0"]:
                self.until[uid, "ctaw05s03_02", monster] = now + SPOTTED
            if (p := known.get("ctaw01s02")) and self.left(uid) >= size / 2:
                load["pairs"] += 1
                load["energy"] += p["num_1"] * (load["pairs"] % p["num_0"] == 0)
            if "ctaw10s04" in known and weak and any(now - when < RAPID for when in self.precise):
                self.load(slot, 1)
            if p := known.get("311"):
                if load["armed"] and load["until"] > now:
                    load["armed"] -= weak
                else:
                    load["armed"], load["row"] = 0, load["row"] + 1 if weak else 0
                    if load["row"] >= p["num_0"]:
                        load["armed"], load["row"], load["until"] = int(p["num_2"]), 0, now + p["num_1"]
            if (p := known.get("209")) and load["focus"] >= size / 2:
                self.until[uid, "209"] = now + p["num_1"]
                load["focus"] = 0
            if "197" in known and sum(now - when < 3.0 for when in self.targets.values()) >= 3:
                self.until[uid, "197"] = now + 10.0
            if "344" in known:  # Target Lock
                self.gifts[uid, "344"] = known["344"]["num_0"] * min(LOCK, self.same[1]) / LOCK
            self.precise = [when for when in self.precise if now - when < known.get("130", {}).get("num_0", RAPID)] + [now] * weak
            if (p := known.get("130")) and len(self.precise) >= 3:  # Triple Tap
                self.precise = []
                self.load(slot, int(p["num_1"]), free=True)
            if (p := known.get("289")) and weak and random.random() < REBATE[0]:  # Bullseye Rebate
                self.load(slot, p["num_0"])
        if known.keys() & {"286", "629"} and not self.heavy:
            self.stored[uid] = min(self.stored[uid] + 1, 5)
        if self.heavy and self.charged:
            if not self.landed:
                self.landed = True
                self.blows[uid] += 1
            for perk, seconds in (("331", "num_2"), ("e212", "num_1")):
                if p := known.get(perk):
                    self.until[uid, perk] = now + p[seconds]
        for perk in ("610", "384"):  # Misfortune's Confetti, Splash Zone
            if (p := known.get(perk)) and not blast:
                for other in self.session.nine.gifts.near(enemy.pos, RICOCHET, monster)[:1]:
                    self.session.nine.gifts.hurt(other, amount * p["num_0"])
        if (p := known.get("174")) and blast:  # Double Whammy
            self.session.nine.gifts.hurt(monster, amount * p["num_0"])

    def swing(self, charged):
        """A heavy blow with a sword. charged: with all of its energy."""
        self.charged, self.landed, self.power = charged, False, 0
        if charged:
            self.power = self.stored.pop(self.hand, 0)

    def matches(self, monster):
        """Whether the enemy has a shield of the element of the weapon in his hands."""
        shield, uid = self.session.shields.on.get(monster), self.hand
        return bool(shield and shield.now > 0 and combat.table("WeaponData").get(
            self.session.weapons[uid]["weaponID"], {}).get("elementType") == shield.element)

    def bursting(self, how):
        """How much stronger the explosion of a shield of the same element is."""
        p = self.of(self.hand).get("ctaw10s01_02") if isinstance(how, str) else None
        return 1.0 + p["num_0"] if p else 1.0

    def cracked(self, monster, how, shinka=False, same=False):
        """The shield of an enemy is gone. how: as for killed; shinka: it was that of a Shinka for precise hits, of which ot108 says nothing; same:
        it was of the element of the hit."""
        if not isinstance(how, str) or not (known := self.of(self.hand)):
            return
        if (p := known.get("ot108")) and not shinka:
            self.load(self.session.slot, p["num_0"])
        if "ctaw05s03" in known:
            self.load(self.session.slot, 1.0, free=same)
        if p := known.get("e211"):
            self.open[monster] = time.monotonic() + p["num_0"], p["num_1"]

    def exposed(self, monster):
        """How much more everything hurts this enemy."""
        until, more = self.open.get(monster, (NEVER, 0.0))
        return 1.0 + more * (until > time.monotonic())

    def others(self, slot, share):
        """The weapons that are away get bullets, too."""
        for other in [other for other in self.session.ammo if other != slot]:
            self.load(other, share)

    def fought(self, now):
        if now - self.last > FIGHT:
            self.fight = now
        self.last = now

    def killed(self, monster, enemy, weak, how):
        """how: the id of the weapon, or the number of the skill; None: something else."""
        now, hand, session = time.monotonic(), self.hand, self.session
        gun, near = isinstance(how, str), math.dist(session.position, enemy.pos)
        blow = isinstance(how, int) and session.abilities.place(how) == "activeSkill_3"
        for slot, ammo in list(session.ammo.items()):
            uid, known = ammo[0], self.of(ammo[0])
            mine, load, size = gun and uid == hand, self.loads[uid], self.size(uid)
            if not known:
                continue
            hit = now - self.marks.get(monster, {}).get(uid, NEVER) < 5.0
            for what, true in ((ANY_KILL, True), (KILL, mine), (PRECISE_KILL, mine and weak), (CLOSE_KILL, mine and near <= combat.NEAR),
                               (SAME_KILL, hit)):
                if true:
                    self.happened(what, uid)
            if "137" in known and blow:
                self.grow(uid, "137")
            if (p := known.get("129")) and blow:  # Grave Robber
                self.load(slot, p["num_0"])
            if (p := known.get("ot107")) and gun and not mine:  # Sequential Activation
                self.load(slot, p["num_0"])
            if not mine:
                continue
            load["kills"] += 1
            load["shot kills"] += 1
            load["top kills"] += self.left(uid) >= size / 2
            load["precise kills"] += weak
            self.kills[uid] = [when for when in self.kills[uid] if now - when < 8.0] + [now]
            quick = sum(now - when < 3.0 for when in self.kills[uid])
            if (p := known.get("212")) and now - self.loaded.get(uid, NEVER) < 3.0:  # Quick Reflexes
                self.gifts[uid, "212"] = p["num_0"]
            if (p := known.get("306")) and weak:
                self.until[uid, "306"], load["memory"] = now + p["num_0"], int(p["num_1"])
            if "642" in known and weak:
                self.until[uid, "642"] = now + 6.0
            for perk, share in (("178", "num_0"), ("636", "num_0")):  # Subsistence, Sinful Karma
                if p := known.get(perk):
                    self.load(slot, p[share] * (2 if perk == "636" and known.keys() & {"217", "268"} else 1))
            if "268" in known and self.grown[uid, "268"][0] in (3, 5):
                self.load(slot, 1.0)
            if p := known.get("368"):
                self.load(slot, p["num_1" if weak else "num_0"])
                self.others(slot, p["num_1" if weak else "num_0"])
            if "ctaw06s02" in known or weak and known.keys() & {"ctaw08s05_01", "ctaw09s02"}:
                self.load(slot, 1.0)
            if (p := known.get("ctaw01s02")) and self.left(uid) >= size / 2:
                load["energy"] += p["num_2"]
            tier = combat.table("BasePrefab/MonsterPrefab").get(enemy.prefab_id, {}).get("numericTier", 1)
            if "ctaw11s02" in known and quick + (tier > 2) >= 2:  # a strong one counts for two
                self.mend()
            if "e181" in known:
                self.mend()
                if weak:
                    self.load(slot, 1.0)
            if self.heavy and self.charged:
                if p := known.get("329"):
                    self.until[uid, "329"] = now + p["num_1"]
                if p := known.get("e212"):
                    self.until[uid, "e212 kill"] = now + p["num_1"]
            if (p := known.get("289")) and weak and random.random() < REBATE[1]:
                self.load(slot, p["num_1"])
            if (p := known.get("ot106")) and self.shield and now - self.shield[0] < 10.0:  # Disturbance
                self.shield = self.shield[:1] + self.shield[2:] if len(self.shield) > 1 else []
                self.load(slot, p["num_0"])
            if (p := known.get("ot102")) and near <= p["num_0"]:  # Yelnya Guards
                self.mend()
            if (p := known.get("614")) and self.life() < p["num_0"]:  # Defiant Blood
                self.until[uid, "614"] = now + p["num_2"]
                self.mend()
            if (p := known.get("200")) and quick >= 2:  # Unrelenting
                session.combat.heal(p["num_0"])
            if (p := known.get("116")) and weak:  # Dragonfly
                shot = combat.weapon(how)[1].get("maxHitDamageMonster", 25.0) * combat.better(session.weapons[uid])
                session.nine.gifts.blast(tuple(enemy.pos), p["num_0"], shot * p["num_1"], monster)
            if (p := known.get("193")) and load["shots"] <= 3:
                shot = combat.weapon(how)[1].get("maxHitDamageMonster", 25.0) * combat.better(session.weapons[uid])
                session.nine.gifts.blast(tuple(enemy.pos), 4.0, shot * p["num_1"], monster)
        self.marks.pop(monster, None)
        self.targets.pop(monster, None)
        self.open.pop(monster, None)

    def mend(self):
        """His health comes back at once."""
        self.session.combat.hurt = NEVER

    def load(self, slot, number, free=False):
        """Bullets come into the magazine by themselves: a share of it, or so many. free: not from the reserve."""
        ammo = self.session.ammo[slot]
        size = combat.magazine(ammo[1])[0]
        number = min(max(1, round(size * number)) if isinstance(number, float) else number, max(0, size - ammo[2]), 999 if free else ammo[3])
        if number > 0:
            ammo[2] += number
            ammo[3] -= 0 if free else number
            self.session.show_ammo(slot, reloaded=True)

    def reloaded(self, slot):
        """He has reloaded, or something has done it for him. Returns how many bullets more than usual are in it."""
        now, uid = time.monotonic(), self.session.ammo[slot][0]
        known, load, size = self.of(uid), self.loads[uid], self.size(uid)
        for key in [key for key in self.gifts if key[0] == uid]:
            del self.gifts[key]
        for perk in known.keys() & GROWS.keys():
            if GROWS[perk][3] == RELOAD:
                self.grown.pop((uid, perk), None)
        recent = sum(now - when < 8.0 for when in self.kills[uid])
        if (p := known.get("103")) and load["kills"]:
            self.until[uid, "103"] = now + p["num_1"]
        if (p := known.get("134")) and recent:
            self.until[uid, "134"] = now + p["num_1"]
        if p := known.get("627"):  # Ensured Yields
            self.gifts[uid, "627"] = p["num_0"] if load["kills"] else p["num_1"] * min(1.0, load["hits"] / size)
        if p := known.get("307"):  # Incline Relay
            self.gifts[uid, "307"] = p["num_0"] * min(p["num_1"], load["precise kills"])
        if (p := known.get("195")) and self.kills[uid] and now - self.kills[uid][-1] < p["num_0"]:
            self.others(slot, 1.0)
        more = 0.0
        if p := known.get("183"):  # Ambitious Assassin
            more += p["num_0"] * min(p["num_1"], recent)
        if p := known.get("199"):  # Clown Cartridge
            more += random.uniform(p["num_0"], p["num_1"])
        self.loads[uid] = collections.Counter({"reloaded kills": recent})
        self.loaded[uid] = now
        return round(size * more)

    def swap(self, slot):
        """He takes another weapon into his hands."""
        now, uid = time.monotonic(), self.session.ammo.get(slot, [None])[0]
        for one, known in self.all:
            if one != uid:
                self.stowed.setdefault(one, now)
                if "165" in known:
                    self.grown.pop((one, "165"), None)
                self.loads[one]["focus"] = 0
        if (p := self.of(uid).get("121")) and now - self.stowed.get(uid, now) >= p["num_0"]:  # Auto-Loading Holster
            self.load(slot, 1.0)
        if self.stowed.pop(uid, None) is not None:
            self.drawn, self.eager = now, 0.0
            self.same, self.precise = [None, 0], []  # hits in a row are those of one weapon

    def hurt(self, share):
        """An enemy has hurt him. share: of all that he has."""
        now, before = time.monotonic(), self.life()
        self.fought(now)
        self.calm = now
        self.wounds = [one for one in self.wounds if now - one[0] < LARGE[1]] + [(now, share)]
        if sum(part for _, part in self.wounds) >= LARGE[0]:
            self.happened(HURT)
        for slot, ammo in list(self.session.ammo.items()):
            p = self.of(ammo[0]).get("132")  # Pulse Monitor
            if p and before < p["num_0"] and now > self.until.get((ammo[0], "132"), NEVER):
                self.until[ammo[0], "132"] = now + 10.0
                self.load(slot, 1.0)

    def broken(self):
        """His shield is gone."""
        most = max((int(known["ot106"]["num_2"]) for _, known in self.all if "ot106" in known), default=0)
        self.shield = [time.monotonic()] * (most + 1) if most else []

    def mended(self):
        """His health has begun to come back."""
        self.happened(MENDED)

    def picked(self, slot):
        """He has found ammunition for a weapon."""
        ammo = self.session.ammo[slot]
        known, size = self.of(ammo[0]), self.size(ammo[0])
        if "e158" in known or "297" in known and ammo[2] <= size / 2:  # one of an exotic weapon; Low-ammo Phobia
            self.load(slot, 1.0)
        if (p := known.get("117")) and ammo[3]:  # Overflow
            more = min(ammo[3], max(0, round(size * (1.0 + p["num_0"])) - ammo[2]))
            ammo[2:] = ammo[2] + more, ammo[3] - more
            self.session.show_ammo(slot, reloaded=True)

    def died(self):
        for key in [key for key, _ in self.grown.items() if GROWS[key[1]][3] == LIFE]:
            del self.grown[key]
