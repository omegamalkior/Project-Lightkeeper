"""Traits, Weapon Mastery, Ascend and the talents that wait for something, in simulated fights: python -I tools/test_traits.py

Needs your own runtime/tables, see simfight.py."""
import math
import os
import re
import sys
import types

sys.path.append(os.path.dirname(os.path.abspath(__file__)))  # last: dis.py here is not the one of Python
import simfight  # noqa: E402
from simfight import check, clock, combat, done  # noqa: E402
import abilities  # noqa: E402
import relics  # noqa: E402
import talents  # noqa: E402
import traits  # noqa: E402

M = b"M" * 16
PREFABS = combat.table("BasePrefab/MonsterPrefab")
COMMON, ELITE, BOSS = (next(k for k, v in PREFABS.items() if v.get("numericTier", 1) == tier) for tier in (1, 2, 4))
ARMS = combat.table("WeaponData")
GUN = next(k for k in ARMS if combat.weapon(k)[1].get("maxHitDamageMonster", 0) > 5 and abilities.info(abilities.shots(k)[0]).get("clsName") != "SkillSword")
SWORD = next(k for k in ARMS if abilities.info(abilities.shots(k)[0]).get("clsName") == "SkillSword")
value = traits.number


def hero(role, talent=(), trait=(), mastery=0, prime=0, prefab=COMMON):
    """Somebody with these talents and so on, and an enemy 10 metres away."""
    s = simfight.session(role)
    s.artifacts.places = lambda r: {}
    levels = {**{60 + n: 1 for n in talent}, **{50 + n: 1 for n in trait}, **{41 + n: 1 for n in range(mastery)}}
    s.avatar["roles"] = {role: {"primeLevel": prime, "reliquaryData": {"levelData": {str(place): 1 for place in levels}}}}
    s.relics.levels = {role: {**{place: int(place in relics.AT_FIRST) for place in relics.FIELDS}, **levels}}
    s.combat.props()
    s.landed, s.reads = True, 0
    s.combat.depth, s.arrived = -math.inf, True
    s.abilities.first(role, GUN)
    enemy = types.SimpleNamespace(eid=M, prefab_id=prefab, pos=(10.0, 0.0, 0.0), walker=None, immune=False, bursts=False, parts=[], session=s)
    s.enemies.find = lambda eid: enemy if eid == M else None
    s.monsters[M] = s.full[M] = 1e9
    s.places[M] = [10.0, 0.0, 0.0]
    s.weapons = {"W": {"weaponID": GUN, "level": 60, "enhanceLevel": 0}}
    s.ammo, s.slot = {"kinetic": ["W", GUN, 10, 100]}, "kinetic"
    s.traits.reset()
    return s


def cast(s, skill):
    s.abilities.cast(skill, 1)


def hit(s, skill, spell=None):
    """An ability hits, as the client reports it. Returns what it costs."""
    before = s.monsters[M]
    s.abilities.skills[5], s.abilities.spells[5] = skill, spell or -1
    s.abilities.hit(5, M, {combat.KEY_HIT_POS: [10.0, 1.0, 0.0]})
    return before - s.monsters[M]


def shoot(s):
    before = s.monsters[M]
    s.shoot(M, {combat.KEY_HIT_POS: [10.0, 1.0, 0.0]}, False)
    return before - s.monsters[M]


def wait(s, seconds):
    for _ in range(round(seconds * 10)):
        clock[0] += 0.1
        s.traits.tick(clock[0])


def wounded(s):
    s.combat.life["hp"] = 1.0


def healed(s, do):
    wounded(s)
    do()
    return s.combat.life["hp"] - 1.0


PLAIN = shoot(hero("h308"))


def more(name, s, want):
    check(name, shoot(s) / PLAIN, want, 1e-5)


# ---- Ascend: what sets it off, each level, and that it ends ----
SETS = {"h103": (lambda s: s.traits.killed(M, None), 6), "h104": (lambda s: cast(s, 1815), 6), "h108": (lambda s: cast(s, 2212), 25),
        "h204": (lambda s: s.traits.hurt(), combat.HEALTH_AFTER), "h206": (lambda s: hit(s, 1632), 10), "h211": (lambda s: cast(s, 1387), 32),
        "h301": (lambda s: hit(s, 979), 8), "h303": (lambda s: cast(s, 1895), 8), "h305": (lambda s: cast(s, 1627), 8),
        "h309": (lambda s: cast(s, 1055), 80), "h311": (lambda s: hit(s, 452), 15), "h312": (lambda s: hit(s, 855), 10)}
for role, (do, seconds) in SETS.items():
    for level in (1, 3, 5):
        s, share = hero(role, prime=level), value(f"{role[1:]}_prime_1", level)
        more(f"{role} Ascend {level}: not yet", s, 1)
        do(s)
        more(f"{role} Ascend {level}", s, 1 + share)
        less = value(f"{role[1:]}_prime_2", level) if role in traits.RESISTANCE else 0
        check(f"{role} Ascend {level}: hits hurt less", s.traits.guard, 1 - less)
        clock[0] += seconds + 0.1
        more(f"{role} Ascend {level}: over", s, 1)
    s = hero(role)
    do(s)
    more(f"{role} without Ascend", s, 1)
check("Ascend 1 and 5 of Wolf", value("308_prime_1", 5) / value("308_prime_1", 1), 2.5)
for role in ("h206", "h312"):
    s = hero(role, prime=1)
    SETS[role][0](s)
    s.traits.hurt()
    more(f"{role} Ascend: a hit that he takes ends it", s, 1)
s = hero("h115", prime=1)
cast(s, 1414)
more("h115 Ascend needs the Overshield of a trait", s, 1)
s = hero("h115", prime=1, trait=(2,))
cast(s, 1414)
more("h115 Ascend with it", s, 1 + value("115_prime_1"))
# ---- Wolf ----
for prefab, elite in ((COMMON, 0), (ELITE, 1), (BOSS, 1)):
    s = hero("h308", trait=(3,), prefab=prefab)
    base = shoot(hero("h308", prefab=prefab))
    check(f"Wolf trait 3, {elite}: no fire", shoot(s) / base, 1, 1e-5)
    hit(s, 1792, 1143)
    check(f"Wolf trait 3, {elite}: burns", shoot(s) / base, 1 + elite * value("308_p3_01"), 1e-5)
s = hero("h308", prime=2, mastery=2)
more("Wolf, no fire", s, 1)
hit(s, 1792, 1143)
more("Wolf, Ascend and Weapon Mastery multiply", s, (1 + value("308_prime_1", 2)) * (1 + value("308_g1_02")))
s = hero("h308")
hit(s, 1792, 1143)
more("Wolf with nothing", s, 1)
# ---- Weapon Mastery ----
READY = {"h103": lambda s: cast(s, 219), "h305": lambda s: cast(s, 1635), "h308": lambda s: hit(s, 1792, 1143), "h309": lambda s: cast(s, 2805),
         "h310": lambda s: hit(s, 737), "h301": lambda s: hit(s, 979)}
for role, names in traits.MASTERY.items():
    for steps in range(6):
        s = hero(role, mastery=steps)
        more(f"{role} mastery {steps}: not yet", s, 1)
        READY[role](s)
        more(f"{role} mastery {steps}", s, 1 + (value(names[steps - 1]) if steps else 0))
s = hero("h301", mastery=5)
s.weapons["W"]["weaponID"] = s.ammo["kinetic"][1] = SWORD
base = shoot(s)
hit(s, 979)
check("Siorra, sword", shoot(s) / base, 1 + value("301_g5_02"), 1e-5)
s = hero("h305", mastery=1)
cast(s, 1635)
check("Ning Fei: six shots", sum(shoot(s) > PLAIN * 1.01 for _ in range(10)), 6)
s = hero("h309", mastery=1, talent=(3,))
cast(s, 2805)
more("Helhest talent 3", s, 1 + value("309_g1_03") + value("309_t3_02"))
for steps, seconds in ((3, 4), (4, 7)):
    s = hero("h103", mastery=steps)
    start = clock[0]
    cast(s, 219)
    while shoot(s) > PLAIN * 1.01:
        clock[0] += 0.5
    check(f"Gwynn mastery {steps}: seconds", clock[0] - start, seconds, 0.51)
# ---- talents and traits of abilities ----
for role, which, skill, spell, name in (("h103", 3, 219, 2065, "103_t3_01"), ("h103", 5, 219, 871, "103_t5_01"), ("h104", 4, 1814, 1218, "104_t4_01"),
                                        ("h102", 3, 42, 924, "102_t6_01"), ("h305", 3, 1635, 940, "305_t3_04"), ("h204", 5, 228, 214, "204_t4_03"),
                                        ("h108", 5, 2374, 1652, "108_t5_11")):
    check(f"{role} talent {which}", hit(hero(role, (which,)), skill, spell) / hit(hero(role), skill, spell), 1 + value(name), 1e-5)
    others = [n for n in range(1, 7) if n != which and (role, n) != ("h103", 1)]
    check(f"{role}: the other talents", hit(hero(role, others), skill, spell) / hit(hero(role), skill, spell), 1, 1e-5)
for many, want in ((1, 0.1), (2, 0.2), (5, 0.3)):
    s = hero("h102", trait=(2,))
    s.traits.many = many
    check(f"Ikora's Super, {many} enemies", hit(s, 43, 960) / hit(hero("h102"), 43, 960), 1 + want, 1e-5)
s, plain = hero("h305", trait=(2,)), hit(hero("h305"), 1728, 426)
for n in range(13):
    check(f"Ning Fei's Super, hit {n + 1}", hit(s, 1728, 426) / plain, 1 + min(1, n * 0.1), 1e-5)
clock[0] += 5.1
check("Ning Fei's Super, later", hit(s, 1728, 426) / plain, 1, 1e-5)
s = hero("h104", (1,))
more("Tan-2, mode not known", s, 1)
check("Tan-2, mode not known: guard", s.traits.guard, 1)
cast(s, 1814)
more("Tan-2, Duskstar", s, 1 + value("104_t1_02"))
cast(s, 1815)
more("Tan-2, Dawnstar", s, 1)
check("Tan-2, Dawnstar: guard", s.traits.guard, 1 - value("104_t1_03"))
s = hero("h305", (2,))
cast(s, 1627)
more("Ning Fei, first hit out of the invisibility", s, 1 + value("305_t3_02"))
clock[0] += 2.9
more("Ning Fei, 2.9 s later", s, 1 + value("305_t3_02"))
clock[0] += 0.2
more("Ning Fei, 3.1 s later", s, 1)
s = hero("h305", (2,))
cast(s, 1627)
wait(s, 5.0)
more("Ning Fei, not used: 5 s", s, 1 + value("305_t3_02"))
wait(s, 0.7)
more("Ning Fei, not used: 5.7 s", s, 1)
s = hero("h105", (6,))
cast(s, 205)
more("Attal, no Super", s, 1)
cast(s, 1909)
cast(s, 205)
more("Attal, Mint Mend in the Super", s, 1 + value("105_t6_01"))
# ---- health ----
base = combat.weapon(GUN)[1]["maxHitDamageMonster"]
s = hero("h301", (2,))
check("Siorra talent 2: no mark", healed(s, lambda: shoot(s)), 0)
hit(s, 979)
check("Siorra talent 2", healed(s, lambda: shoot(s)), base * value("301_p1_01"), 1e-5)
check("Siorra talent 2, killed", healed(s, lambda: s.traits.killed(M, GUN)), s.combat.full["hp"] * value("301_p1_02"), 1e-5)
s = hero("h108", (1,))
hit(s, 2029)
check("Estela talent 1", healed(s, lambda: shoot(s)), base * value("108_t1_01"), 1e-5)
s = hero("h303", (2,))
check("Jaren talent 2: not yet", healed(s, lambda: shoot(s)), 0)
cast(s, 1895)
check("Jaren talent 2", healed(s, lambda: shoot(s)), base * value("303_t2_03"), 1e-5)
s = hero("h303", trait=(2,))
check("Jaren trait 2", healed(s, lambda: hit(s, 1896, 1475)), abilities.number("@303_a1_11") * value("303_p2_01"), 1e-5)
s = hero("h105", trait=(1,))
cast(s, 1909)
check("Attal trait 1", healed(s, lambda: wait(s, 30)), 20 * value("105_p1_03"), 1e-5)
s = hero("h103", (4,))
check("Gwynn talent 4", healed(s, lambda: s.combat.heal(10)), 10 * (1 + value("103_t4_01")), 1e-5)


# ---- energy ----
def energy(s, skill):
    """What the client has been told last about the button of this ability."""
    told = []
    s.set_attr = lambda eid, path, what, *rest: told.append(what) if path[:2] == ["Slot_slotData", abilities.info(skill)["FireType"]] and (
        path[2:] == ["curEnergy"]) else None
    return told


s = hero("h207", trait=(1,))
told = energy(s, 2147)
cast(s, 2147)
for _ in range(5):
    s.traits.killed(M, 2147)
check("Finnala trait 1: at most 60", told[-1], 100 * value("207_p1_02"), 1e-5)
clock[0] += 2
cast(s, 2147)
clock[0] += 5
s.traits.killed(M, 2147)
check("Finnala trait 1: with what has come back", told[-1], 5 * 100 / abilities.number("@207_a2_01") + 100 * value("207_p1_01"), 1e-4)
clock[0] += 100
s.traits.killed(M, 2147)
check("Finnala trait 1: never more than full", told[-1], 100)
s = hero("h305", trait=(1,))
told = energy(s, 1627)
s.traits.killed(M, 1635)
check("Ning Fei trait 1: full already", len(told), 0)
cast(s, 1627)
s.traits.killed(M, 1635)
check("Ning Fei trait 1", told[-1], 100)
s = hero("h312", (1,))
told = energy(s, 855)
cast(s, 855)
hit(s, 855)
check("Efrideet talent 1, health", healed(s, lambda: s.traits.killed(M, GUN)), value("312_t1_01"), 1e-5)
check("Efrideet talent 1, energy", told[-1], 100 * value("312_t1_02"), 1e-5)
s = hero("h206", trait=(3,))
cast(s, 1640)
clock[0] += 20
until = s.abilities.until
for _ in range(9):
    s.traits.killed(M, 1641)
check("Maru trait 3: at most half", s.abilities.until - until, 30 * value("206_p3_04"), 1e-5)
cast(s, 1632)
s.traits.killed(M, 1641)
check("Maru trait 3: another ability does not change that", s.abilities.until - until, 30 * value("206_p3_04"), 1e-5)
# ---- recharge times ----
for role, which, skill, want in (("h105", 4, 205, 8), ("h207", 3, 2133, 10), ("h104", 3, 1814, abilities.number("@104_a1_13") / 1.5),
                                 ("h104", 3, 1813, abilities.number("@104_a1_13") / 1.5)):
    slot = hero(role, (which,)).abilities.known["Slot_slotData"][abilities.info(skill)["FireType"]]
    check(f"{role} talent {which}: seconds", slot["maxEnergy"] / slot["rateData"]["base"]["rate"], want, 1e-6)
# ---- nothing is left over ----
s = hero("h103", mastery=5, prime=5)
cast(s, 219)
s.traits.killed(M, None)
s.bulwark.data = b"x"
check("Bulwark Ops", s.traits.gun(M, GUN), 1)
s.bulwark.data = None
s.characters.role = "h308"
check("another character", s.traits.gun(M, GUN), 1)
s.characters.role = "h103"
check("and back", s.traits.gun(M, GUN), 1)
s = hero("h103", mastery=5, prime=5)
cast(s, 219)
s.combat.life = {"hp": 1.0, "shield": 0.0}
s.combat.hurt = -math.inf
s.combat.die(None, (s.position, 0.0))
check("dead", s.traits.gun(M, GUN), 1)
s = hero("h104", prime=5)
cast(s, 1815)
hurts = []
for one in (s, hero("h104", prime=5)):
    one.combat.life, one.combat.hurt = {**one.combat.full, "shield": 0.0}, -math.inf
    before = one.combat.life["hp"]
    one.combat.wound(one.enemies.find(M), 50.0, 1)
    hurts.append(before - one.combat.life["hp"])
check("a real hit with Ascend", hurts[0] / hurts[1], 1 - value("104_prime_2", 5), 1e-5)
# ---- every number is in the tables, and a talent has the numbers that its text names ----
known, code = combat.table("SkillLiteParamData"), ""
for name in ("traits.py", "talents.py"):
    with open(os.path.join(simfight.SERVER, name), encoding="utf8") as file:
        code += file.read()
names = set(re.findall(r'"@?(\d{3}_[a-z]\w*)"', code))
check("numbers that are missing", len(names - known.keys()), 0)


def texts(role, field):
    """The numbers in the text of a talent, by the table."""
    found = combat.table("SkillLite/SkillInfo").get(str(combat.table("ReliquaryData")[role[1:]][field]), {})
    return [one.removeprefix("skill_") for one in (found.get("TEXT_TOKEN") or {}).get("detailedDesc", ())]


rows = [(role, which, name) for kind in (talents.STRONGER, talents.SOONER) for role, found in kind.items() for which, _, name in found]
rows += [(role, which, name) for role, found in traits.SPELLS.items() for which, _, name in found]
rows += [(role, which, name) for role, (which, _, name) in talents.FASTER.items()]
for role, which, name in rows:
    named = texts(role, f"talent_{which}")
    if role == "h308" and which == 3:  # its text has no number of its own
        continue
    check(f"{role} talent {which} has {name}: {named}", name in named, 1)
done()
