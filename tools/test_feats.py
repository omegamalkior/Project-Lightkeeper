"""Skills of artifacts, and talents, in simulated fights: python -I tools/test_feats.py

Needs your own runtime/tables, see simfight.py."""
import math
import re
import types
import os
import sys

sys.path.append(os.path.dirname(os.path.abspath(__file__)))  # last: dis.py here is not the one of Python
import simfight  # noqa: E402
from simfight import check, clock, combat, done  # noqa: E402
import artifacts  # noqa: E402
import feats  # noqa: E402
import relics  # noqa: E402
import talents  # noqa: E402

P = combat.table('SkillLiteParamData')


def session(skill=None, level=5):
    """A player who wears one artifact with this skill, or none."""
    s = simfight.session()
    if skill:
        kinds = combat.table('ArtifactModuleLaunchData')
        num = next((k for k, v in kinds.items() if v['skillID'] == skill))
        need = combat.table('ArtifactS4LevelUpData')['60'][str(level)]['value']
        s.avatar['artifacts'] = {'A': {'id': int(num), 'level': 60, 'enLevel': 0, 'enExp': 0, 'randAttr': {'101': need}, 'fixAttr': {}}}
        s.artifacts.places = lambda role: {'1': 'A'}
    s.combat.props()
    return s


def n(skill, name, lv=5):
    """A number of a skill at a level."""
    v = P[f'Artifact_Att_{skill}_{name}']
    return v.get(f'PVEVal_{lv}', v['PVEVal'])


M = b'M' * 16
prefabs = combat.table('BasePrefab/MonsterPrefab')
common = next((k for k, v in prefabs.items() if v.get('numericTier', 1) == 1))
elite = next((k for k, v in prefabs.items() if v.get('numericTier', 1) == 3))
bullets = combat.table('BulletData')
gun = next((k for k, v in combat.table('WeaponData').items() if combat.weapon(k)[1].get('maxHitDamageMonster',
    0) > 5 and combat.weapon(k)[1].get('hitRatio', 1) > 1))


def arm(s, away=10.0, prefab=common):
    e = types.SimpleNamespace(eid=M, prefab_id=prefab, pos=(away, 0.0, 0.0), walker=None, immune=False, bursts=False, parts=[], session=s)
    s.enemies.find = lambda eid: e if eid == M else None
    s.monsters[M] = s.full[M] = 1000000000.0
    s.places[M] = [away, 0.0, 0.0]
    s.weapons = {'W': {'weaponID': gun, 'level': 60, 'enhanceLevel': 0}}
    s.ammo = {'kinetic': ['W', gun, 10, 100]}
    s.slot = 'kinetic'
    return e


def dealt(s, grenade=False, away=10.0, do=None):
    """Damage that really reaches the enemy through Prologue.shoot."""
    arm(s, away)
    if do:
        do(s)
    before = s.monsters[M]
    s.shoot(M, {combat.KEY_HIT_POS: [away, 1.0, 0.0]}, grenade)
    return before - s.monsters[M]


def air(s):
    s.landed = False


def walk(s):
    s.landed = True
    s.feats.tick(clock[0])
    s.position = (1.0, 0.0, 0.0)
    s.feats.tick(clock[0])


def stand(s):
    s.landed = True
    s.feats.moved = -math.inf


def gun_ratio(name, skill, want, level=5, do=stand, grenade=False, away=10.0):
    a, b = (session(skill, level), session())
    check(name, dealt(a, grenade, away, do) / dealt(b, grenade, away, do), want, 1e-05)


# weapons, each level, and each condition the other way round
for lv in (1, 3, 5):
    gun_ratio(f'1562 standing lv{lv}', 1562, 1 + n(1562, 'ratio_1', lv), lv)
gun_ratio('1562 while moving: nothing', 1562, 1, do=walk)
gun_ratio('1562 in the air: nothing', 1562, 1, do=air)
gun_ratio('1567 moving', 1567, 1 + n(1567, 'ratio'), do=walk)
gun_ratio('1567 standing: nothing', 1567, 1)
gun_ratio('1559 airborne', 1559, 1 + n(1559, 'ratio'), do=air)
gun_ratio('1564 airborne gun', 1564, 1 + n(1564, 'ratio_2'), do=air)
gun_ratio('1565 is not for guns', 1565, 1, do=walk)
gun_ratio('1671 at 10 m', 1671, 1)
gun_ratio('1671 at 25 m', 1671, 1 + n(1671, 'ratio_1'), away=25.0)
gun_ratio('1671 at 35 m', 1671, 1 + n(1671, 'ratio_2'), away=35.0)
gun_ratio('1664 body', 1664, 1 + n(1664, 'ratio_2'))
s = session(1664)
arm(s)
stand(s)
check('1664 precise', s.feats.gun(True, False, 10), 1 - n(1664, 'ratio_1'))
check('1664 blast: nothing', s.feats.gun(False, True, 10), 1)
s = session(1943)
arm(s)
stand(s)
check('1943 blast', s.feats.gun(False, True, 10), 1 + n(1943, 'ratio_1'))
check('1943 bullet: nothing', s.feats.gun(False, False, 10), 1)


def lost(s):
    s.combat.life['hp'] = 0.45 * s.combat.full['hp']


gun_ratio('1618 at 45 % health', 1618, 1 + 5 * n(1618, 'ratio_2'), do=lambda s: (stand(s), lost(s)))
# abilities
for sk, do, want in ((1565, walk, 1 + n(1565, 'ratio')), (1565, stand, 1), (1567, walk, 1 + n(1567, 'ratio')), (1564, air, 1), (1671,
    stand, 1)):
    a, b = (session(sk), session())
    do(a)
    do(b)
    check(f'{sk} ability {do.__name__}', a.combat.skilled('activeSkill_1') / b.combat.skilled('activeSkill_1'), want)
# cast -> 10 s
s = session(1672)
arm(s)
stand(s)
check('1672 before', s.feats.gun(False, False, 10), 1)
s.feats.cast('activeSkill_3')
check('1672 melee: nothing', s.feats.gun(False, False, 10), 1)
s.feats.cast('activeSkill_1')
check('1672 after a cast', s.feats.gun(False, False, 10), 1 + n(1672, 'ratio'))
clock[0] += 9.9
check('1672 9.9 s', s.feats.gun(False, False, 10), 1 + n(1672, 'ratio'))
clock[0] += 0.2
check('1672 10.1 s', s.feats.gun(False, False, 10), 1)
# hits taken, through Combat.wound


def lost_to(s, do=stand, away=10.0):
    e = arm(s, away)
    do(s)
    s.reads = 0
    s.combat.hurt = -math.inf
    s.combat.life = dict(s.combat.full)
    s.combat.life['shield'] = 0.0
    hp = s.combat.life['hp']
    s.combat.wound(e, 100.0, 1)
    return hp - s.combat.life['hp']


for sk, do, want in ((1615, stand, 1 - n(1615, 'ratio')), (1615, walk, 1), (1617, air, 1 - n(1617, 'ratio')), (1677, walk, 1 - n(1677,
    'ratio')), (1562, stand, 1 - n(1562, 'ratio_2')), (1593, stand, 1 - n(1593, 'ratio_2'))):
    check(f'{sk} hit taken {do.__name__}', lost_to(session(sk), do) / lost_to(session(), do), want, 1e-05)
s = session(1682)
s.weapons = {}
arm(s)
s.cs_Weapon__OnReloadEnd(b'', 'kinetic')
check('1682 after a reload', s.feats.guard, 1 - n(1682, 'ratio'))
clock[0] += 3.1
check('1682 later', s.feats.guard, 1)
# health and shield
b = session().combat.full
for sk, h, sh in ((1556, 1 - n(1556, 'ratio_1'), 1 + n(1556, 'ratio_2')), (1597, 1 + n(1597, 'ratio_2'), 1 - n(1597, 'ratio_1')), (1593,
    1 - n(1593, 'ratio_1'), 1)):
    f = session(sk).combat.full
    check(f'{sk} health', f['hp'] / b['hp'], h)
    check(f'{sk} shield', f['shield'] / b['shield'], sh)
# taken off again
s = session(1556)
s.artifacts.places = lambda role: {}
s.combat.grow()
check('1556 taken off', s.combat.full['hp'], b['hp'])
check('1556 shield is capped', s.combat.life['shield'] <= s.combat.full['shield'], 1)
# kills with an ability


def heal_after(sk, prefab, how, place='activeSkill_1'):
    s = session(sk)
    e = arm(s, prefab=prefab)
    s.abilities.place = lambda k: place
    s.combat.life['hp'] = 100.0
    s.feats.killed(e, how)
    return (s.combat.life['hp'] - 100) / s.combat.full['hp']


check('1573 common', heal_after(1573, common, 5), n(1573, 'ratio_1'))
check('1573 elite', heal_after(1573, elite, 5), n(1573, 'ratio_2'))
check('1573 with a gun', heal_after(1573, elite, gun), 0)
check('1573 a burn or perk', heal_after(1573, elite, None), 0)
# low health; levels of attributes go to 10
for sk, least, share in ((1390, 0.5, 'ratio_2'), (1537, 0.3, 'ratio_2')):
    s = session()
    s.feats.levels[sk] = 10
    full = s.combat.full['hp']
    s.combat.life['hp'] = (least + 0.01) * full
    s.feats.hurt()
    check(f'{sk} above', s.combat.life['hp'] / full, least + 0.01)
    s.combat.life['hp'] = low = (least - 0.1) * full
    s.feats.hurt()
    ticks = 0
    if sk == 1537:
        for _ in range(100):
            clock[0] += 0.1
            s.feats.tick(clock[0])
        check('1537 six parts', (s.combat.life['hp'] - low) / full, 6 * n(sk, share, 10))
    else:
        check('1390 heals', (s.combat.life['hp'] - low) / full, n(sk, share, 10))
    s.combat.life['hp'] = low
    s.feats.hurt()
    for _ in range(70):
        clock[0] += 0.1
        s.feats.tick(clock[0])
    check(f'{sk} not again so soon', s.combat.life['hp'], low)
    clock[0] += 41
    s.feats.hurt()
    for _ in range(70):
        clock[0] += 0.1
        s.feats.tick(clock[0])
    check(f'{sk} again later', s.combat.life['hp'] > low, 1)
s = session(1615)
s.bulwark.data = b'x'
stand(s)
check('Bulwark Ops: nothing', s.feats.guard, 1)
s = session()
stand(s)
check('no artifacts: gun', s.feats.gun(False, False, 40), 1)
check('no artifacts: guard', s.feats.guard, 1)
check('no artifacts: skill', s.feats.skill(), 1)
# a suit alone (two artifacts: level 1), and the higher level of both
s = session(1671)
artifacts.suits, old = (lambda worn: {1671: 1, 1562: 1}, artifacts.suits)
s.combat.grow()
check('suit and artifact: the higher', s.feats.levels[1671], 5)
check('suit alone', s.feats.levels[1562], 1)
artifacts.suits = old
# death ends what was running, and wound() calls hurt() itself
s = session(1672)
arm(s)
s.feats.cast('activeSkill_1')
s.feats.died()
stand(s)
check('death ends it', s.feats.gun(False, False, 10), 1)
s = session()
s.feats.levels[1390] = 10
e = arm(s)
stand(s)
s.reads = 0
s.combat.hurt = -math.inf
s.combat.life = {'hp': 0.51 * s.combat.full['hp'], 'shield': 0.0}
hp = s.combat.life['hp']
s.combat.wound(e, 40.0, 1)
check('wound() sets 1390 off', 1390 in s.feats.again, 1)
# every number that the code asks for is in the table
src = open(os.path.join(simfight.SERVER, 'feats.py'), encoding='utf8').read()
used = set(re.findall('number\\((\\d{4}), "(\\w+)"', src)) | {(str(k), v[1]) for d in (feats.STRONGER, feats.GUNS, feats.SKILLS,
    feats.WEAKER) for k, v in d.items()} | {(str(k), v) for d in (feats.HEALTH_NUMBER, feats.SHIELD_NUMBER) for k, v in d.items()}
used |= {(str(k), x) for k in (1390, 1537) for x in ('ratio_1', 'ratio_2', 'cd')}
check('numbers missing in the table', sum((f'Artifact_Att_{a}_{b}' not in P for a, b in used)), 0)
# Codex's review: into Bulwark Ops and out again, by its own begin() and leave(), and Combat.tick
for sk in (1556, 1597, 1593):
    for share in (1.0, 0.4):
        s = session(sk)
        plain = session().combat.full
        own = dict(s.combat.full)
        sent = []
        s.set_props = lambda eid, p: sent.append(p)
        s.arrived = True
        s.combat.depth = -math.inf
        s.reads = 0
        s.combat.life = {k: share * v for k, v in own.items()}
        s.combat.hurt = clock[0]
        s.bulwark.begin(b'D' * 16)
        s.combat.tick(clock[0])
        check(f'{sk} at {share}: in, health', s.combat.full['hp'], plain['hp'])
        check(f'{sk} at {share}: in, shield', s.combat.full['shield'], plain['shield'])
        check(f'{sk} at {share}: in, same share', s.combat.life['hp'] / s.combat.full['hp'], share, 0.001)
        check(f'{sk} at {share}: the client knows', sent[0]['finalValue']['maxHP'], plain['hp'])
        count = len(sent)
        s.combat.tick(clock[0])
        check(f'{sk} at {share}: only once', sum(('finalValue' in p for p in sent)), 1)
        s.bulwark.leave()
        s.combat.tick(clock[0])
        check(f'{sk} at {share}: out, health', s.combat.full['hp'], own['hp'])
        check(f'{sk} at {share}: out, shield', s.combat.full['shield'], own['shield'])
        check(f'{sk} at {share}: out, same share', s.combat.life['shield'] / s.combat.full['shield'], share, 0.001)
size = combat.magazine(gun)[0]
for name, left, reserve, want in (('full magazine', size, 100, 1), ('no reserve', 0, 0, 1), ('real reload', 0, 100, 1 - n(1682, 'ratio'))):
    s = session(1682)
    arm(s)
    s.weapons = {}
    s.ammo['kinetic'] = ['W', gun, left, reserve]
    s.cs_Weapon__OnReloadEnd(b'', 'kinetic')
    check('1682 ' + name, s.feats.guard, want)
# ---- talents ----


def hero(role, *unlocked):
    s = session()
    s.characters.role = role
    s.artifacts.places = lambda r: {}
    s.avatar['roles'] = {role: {'reliquaryData': {'levelData': {str(60 + t): 1 for t in unlocked}}}}
    s.relics.levels = {role: {**{p: int(p in relics.AT_FIRST) for p in relics.FIELDS}, **{60 + t: 1 for t in unlocked}}}
    s.combat.grow()
    return s


val = lambda k: P[k]['PVEVal']
places = (talents.ONE, talents.TWO, talents.SUPER)
for role, rows in talents.STRONGER.items():
    for t, where, name in rows:
        a, b, other = (hero(role, t), hero(role), hero(role, *[x for x in range(1, 7) if x != t]))
        for pl in places:
            check(f'{role} talent {t} on {pl}', a.combat.skilled(pl) / b.combat.skilled(pl), 1 + val(name) if pl == where else 1)
        check(f'{role} without talent {t}', other.talents.stronger(where),
            1 + sum((val(n2) for t2, w2, n2 in rows if w2 == where and t2 != t)))


def rates(s):
    s.abilities.first(s.characters.role, gun)
    return {v['skillID']: v['rateData']['base']['rate'] / v['maxEnergy'] for v in s.abilities.known['Slot_slotData'].values() if v['maxEnergy']}


for role, rows in talents.SOONER.items():
    for t, where, name in rows:
        a, b = (rates(hero(role, t)), rates(hero(role)))
        sk = int(relics.abilities(role, {talents.ONE: 21, talents.TWO: 22, talents.SUPER: 1}[where])[0])
        check(f'{role} talent {t}: seconds (were {1 / b[sk]:.0f})', 1 / a[sk], val(name))
        check(f'{role} talent {t}: is sooner', 1 / a[sk] < 1 / b[sk], 1)
        check(f'{role} talent {t}: others the same', sum((a[k] != b[k] for k in b)), 1)
# unlocked while he plays: the next time he takes a weapon the client gets the new rate, once
s = hero('h308')
s.abilities.first('h308', gun)
sent = []
s.set_attr = lambda eid, path, value, *r: sent.append(path)
s.abilities.hold(gun)
check('nothing new: nothing sent', len(sent), 0)
s.avatar['roles']['h308']['reliquaryData']['levelData']['64'] = 1
s.abilities.hold(gun)
check('unlocked: one button sent', len(sent), 1)
s.abilities.hold(gun)
check('and only once', len(sent), 1)
# Wolf's fire, through Abilities.hit
for un, want in (((), val("308_a2_04")), ((3,), val("308_a2_04")), ((5,), val("308_t3_01"))):
    s = hero('h308', *un)
    arm(s)
    s.abilities.spells[7], s.abilities.skills[7] = (1143, 1792)
    s.abilities.hit(7, M, {combat.KEY_HIT_POS: [1.0, 1.0, 0.0]})
    check(f'Wolf burns {un}', s.abilities.fires[M][0] - clock[0], want)
# damage that reaches the enemy: Wolf's strike with and without


def strike(s):
    arm(s)
    s.abilities.spells[8], s.abilities.skills[8] = (1284, 1743)
    b0 = s.monsters[M]
    s.abilities.hit(8, M, {combat.KEY_HIT_POS: [1.0, 1.0, 0.0]})
    return b0 - s.monsters[M]


check('Wolf strike, dealt', strike(hero('h308', 3)) / strike(hero('h308')), 1.5, 1e-06)
done()
