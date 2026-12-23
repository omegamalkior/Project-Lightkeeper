"""Fights: the enemies shoot at the player, who loses health, recovers, dies and comes back (docs/port.md, "Fights").

The client does most of it: it plays the shot of an enemy, lets the bullet fly as inaccurately as the game wants it,
finds out whether it hits, and shows it. The server decides when an enemy shoots and what a hit costs:
- a shot is two calls to the enemy, one right after the other: State.HandleFromRPC(STATE_SHOOT, its skill) and
  Skill.RpcSkillTimelineAction, which plays the one frame of the skill that makes the bullet;
- cidList gives the bullet a number. The client reports its hit under that number, together with the player's own
  (SkillLite.HandleTotalSkillLiteEventFromRPC), if the enemy is in the player's SkillLite_assistReportList.
The numbers are those of the game's tables, or of its ConstData where a comment names it."""
import functools
import itertools
import math
import random
import time

import gate

STATE_DIE, STATE_REBORN, STATE_SHOOT = 50, 53, 220  # UConst.StateCmdType
KEY_ID, KEY_HIT_PART, KEY_HIT_POS = 1, 26, 27  # USkillLiteContextKey.LogicContextKeyCode

# How hard a place is (CombatSceneData), by the first four digits of its number: Jiangshi, the Red Sea. A mission has
# its own in DungeonData
SCENES = {1002: "目的地江石站", 1003: "目的地红海"}
HEALTH_AFTER, SHIELD_AFTER = 2.5, 4.0  # seconds without a hit until they recover (LEAVE_BATTLE_STATE_INTERVAL_HP, _SHIELD)
# What a hit takes from the shield and from the health of a player: DamageHPShieldData, rate 3 and 1, the same for
# everything that hits (CombatUtils.CalcDamageRateForHPShield)
SHIELD_RATE, HEALTH_RATE = 1.0, 0.5
SHOOTERS = 3  # enemies that shoot at the same time; ours
SAFE = 3.0  # seconds after the player has come back in which nothing hurts (PVE_REVIVE_BUFF_DURATION)


@functools.lru_cache(maxsize=None)
def table(name):
    return gate.game_table(name)


def frames(data):
    """The frames of a skill (SunshineData/MonsterSkillData), wherever they are."""
    if isinstance(data, dict):
        if "frameId" in data:
            yield data
        for value in data.values():
            yield from frames(value)
    elif isinstance(data, list):
        for value in data:
            yield from frames(value)


def rules(prefab, scene):
    """How well an enemy fights: a place says it for each rank (numericTier: 1 is a common soldier, 6 a boss)."""
    levels = (table("CombatSceneData").get(scene) or {}).get("monsterDifficulty") or ["1"]
    level = by_rank(prefab, levels)
    return (table("MonsterDifficultyConfigData").get(prefab.get("DifficultyTemplate")) or {}).get(level) or {}


def by_rank(prefab, numbers):
    rank = prefab.get("numericTier")
    if not isinstance(rank, int) or isinstance(rank, bool) or rank < 1:
        rank = 1
    return numbers[min(rank, len(numbers)) - 1]


def growth(level):
    """What an enemy of this level has: baseHp and baseSkillAttack, for each rank."""
    return (table("MonsterLevelGrowthData").get("1") or {}).get(str(level)) or {}


def health(prefab_id, scene, level):
    """Of an enemy. The places have a factor for it (hpSurvivalMulti1), which we leave out: it counts on what a player has
    made of his weapons by then."""
    prefab = table("BasePrefab/MonsterPrefab").get(prefab_id) or {}
    ratio = (rules(prefab, scene).get("Property") or {}).get("initMaxHpRatio", 1.0)
    return ratio * by_rank(prefab, growth(level).get("baseHp") or [100.0])


def _pair(values, default, minimum=None):
    """Normalize a 2-element random range list from table config."""
    if not isinstance(values, (list, tuple)) or not values:
        lo, hi = default
    elif len(values) == 1:
        lo = hi = values[0]
    else:
        lo, hi = values[0], values[1]
    if lo is None or hi is None:
        lo, hi = default
    if lo > hi:
        lo, hi = hi, lo
    if minimum is not None:
        lo, hi = max(minimum, lo), max(minimum, hi)
    return [lo, hi]


class Gun:
    """How an enemy shoots."""
    def __init__(self, prefab, scene, level, skill, frame, seconds):
        self.skill, self.frame, self.snipes = skill, frame["frameId"], frame["Type"] == "NonPlayerSnipe"
        conf = rules(prefab, scene)
        self.burst = _pair(conf.get("emitNum"), (1, 3), minimum=1)  # shots one after the other
        self.warnings = _pair(conf.get("warnFireRound"), (0, 0), minimum=0)  # bursts that miss on purpose, at the start of a fight
        self.first = _pair(conf.get("firstEmitInterval"), (0.0, 0.0), minimum=0.0)
        self.pause = 1.5 if conf.get("GlobalCd") is None else conf["GlobalCd"]
        self.interval = [seconds + wait for wait in _pair(conf.get("emitInterval"), (0.0, 0.0), minimum=0.0)]
        weapon_id = (prefab.get("weaponIDList") or [None])[0]
        dist = (table("WeaponData").get(weapon_id) or {}).get("absoluteDistance") or [0.0, 50.0]
        self.reach = dist[1] if len(dist) > 1 else dist[0]
        self.damage = ((table("BulletData").get(str(frame.get("bulletID"))) or {}).get("maxHitDamage", 0.0) *
                       (1 + by_rank(prefab, growth(level).get("baseSkillAttack") or [0.0])) *
                       (conf.get("Property") or {}).get("initSkillAttackRatio", 1.0) *
                       by_rank(prefab, (table("CombatSceneData").get(scene) or {}).get("attackMulti1") or [1.0]))


@functools.lru_cache(maxsize=None)
def gun(prefab_id, scene, level):
    """The gun of an enemy; None if it has none, or if its tables are missing."""
    prefab = table("BasePrefab/MonsterPrefab").get(prefab_id) or {}
    for skill in (prefab.get("Skill") or {}).get("shootSkillID") or []:
        data = table("SunshineData/MonsterSkillData/" + skill) or {}
        for frame in frames(data.get("skillList")):
            if frame.get("Type") in ("NonPlayerCreateBullet", "NonPlayerSnipe"):
                seconds = ((data.get("skillData") or {}).get("totalTime") or {}).get("mainTrackList", 0.25)
                if seconds is None:
                    seconds = 0.25
                return Gun(prefab, scene, level, skill, frame, seconds)
    return None


@functools.lru_cache(maxsize=None)
def weak_spots(prefab_id):
    """Where a precise shot hurts an enemy more: name (MonsterWeakSpotData) -> its data."""
    model = table("BasePrefab/MonsterPrefab").get(prefab_id, {}).get("Property", {}).get("charid")
    names = table("BaseModel").get(str(model), {}).get("Conf", {}).get("bodyPartList", [])
    return {name: spot for name in names if (spot := table("MonsterWeakSpotData").get(name))}


def weapon(weapon_id):
    """The numbers of a weapon of the player: those of the gun ("Weapon") and of what it shoots ("Bullet")."""
    perk = table("FixPerkData").get(str(table("WeaponData").get(weapon_id, {}).get("fixPerkPropID")), {})
    return perk.get("Weapon", {}), perk.get("Bullet", {})


@functools.lru_cache(maxsize=None)
def explodes(bullet):
    """Whether this is a grenade or a rocket."""
    return bool(table("BulletData").get(str(bullet), {}).get("hitExplode"))


def better(weapon_id, level):
    """How much more damage a weapon does with its gear level."""
    quality = table("ItemData").get(str(table("WeaponData").get(weapon_id, {}).get("itemID")), {}).get("quality", 3)
    return table("WeaponLevelAttr").get(str(quality), {}).get(str(level), {}).get("incValue", 1.0)


def magazine(weapon_id):
    """Bullets: loaded, and in reserve. maxBulletNum says how many magazines that is together; the weapons without it
    never run dry in the client's eyes, and get ten in reserve, as in the recording of the first mission."""
    arm, _ = weapon(weapon_id)
    size = int(arm.get("capacity", 30))
    return size, math.ceil(size * (arm.get("maxBulletNum") or 11)) - size


class Combat:
    """The fights of a session's player."""
    def __init__(self, session):
        self.session = session
        self.numbers, self.bullets = itertools.count(1), {}  # number -> who has shot it
        self.enemies = []  # those that have seen the player
        self.life, self.full, self.recovery = {}, {}, {}  # hp and shield: now, at most, back in a second
        self.hurt = 0.0  # when the player was hit last
        self.recovery_at = time.monotonic()
        self.dead, self.killer = False, None
        self.back = None  # where the player comes back: position, yaw
        self.depth = -math.inf  # below it the player has fallen out of the place

    @property
    def scene(self):
        """CombatSceneData, how hard this place is; the client asks for it too (combatSceneId of each enemy)."""
        dungeon = (table("DungeonData").get(str(self.session.dungeon)) or {}) if self.session.dungeon else {}
        return dungeon.get("combatSceneId") or SCENES.get((self.session.spaceno or 0) // 100, "default")

    @property
    def level(self):
        """Of the enemies: in the open world that of the player (ours), in a mission 1."""
        if self.session.dungeon:
            return 1
        level = self.session.avatar.get("teamLevel")
        return level if isinstance(level, int) and not isinstance(level, bool) and level >= 1 else 1

    def arrive(self):
        """In a new place nothing hurts for a moment, either."""
        self.bullets.clear()
        self.session.abilities.leave()
        self.watch([])
        self.depth = table("SpaceData").get(str(self.session.spaceno), {}).get("fallDeadHeight", -math.inf)
        self.stand_up(self.session.yaw)

    def props(self, role=None):
        """The health of the player, at the login and with a new team level: that of the level, and how fast his role
        (RoleData) gets it back."""
        if role is None:
            chars = getattr(self.session, "characters", None)
            role = getattr(chars, "role", None) or self.session.avatar.get("role") or "h308"
        level = table("RoleTeamLevelData").get(str(self.session.avatar.get("teamLevel", 1)), {})
        self.recover(role)
        self.full = {"hp": float(level.get("baseHp", 250)), "shield": float(level.get("baseShield", 500))}
        self.life = {"hp": 0.0, "shield": 0.0} if self.dead else dict(self.full)
        # finalValue: without it the client divides by 0 when the health changes
        return {**self.life, "maxhp": self.full["hp"], "maxshield": self.full["shield"],
                "finalValue": {"maxHP": self.full["hp"], "maxShield": self.full["shield"]}}

    def recover(self, role):
        """Every character has his own pace."""
        role = table("RoleData").get(role, {})
        self.recovery = {"hp": role.get("hpAutoRecover", 50.0), "shield": role.get("shieldAutoRecover", 125.0)}

    # ---- the enemies ----
    def watch(self, enemies):
        """These enemies have seen the player: the client reports what their bullets hit."""
        self.enemies = enemies
        self.session.set_props(self.session.avatar_id, {"SkillLite_assistReportList": [e.eid.decode() for e in enemies]})

    def shoot(self, enemy, away, now):
        """The next shot of an enemy that sees the player, when it is time for one."""
        gun = enemy.gun
        if gun is None or now < enemy.shoots or away > gun.reach:
            return
        if enemy.shot == enemy.shots:  # the next burst
            if sum(e.shot < e.shots and now < e.shoots + 2 for e in self.enemies) >= SHOOTERS:
                return
            enemy.shot, enemy.shots, enemy.warns = 0, random.randint(*gun.burst), enemy.warnings > 0
            enemy.warnings -= 1
            enemy.shoots = now + random.uniform(*gun.first)
            if enemy.shoots > now:
                return
        enemy.shot += 1
        enemy.shoots = now + (random.uniform(*gun.interval) if enemy.shot < enemy.shots else gun.interval[1] + gun.pause)
        number, player = next(self.numbers), self.session.avatar_id.decode()
        self.bullets[number] = enemy
        self.bullets.pop(number - 100, None)  # long gone
        self.session.entity_call("State.HandleFromRPC", STATE_SHOOT, {
            "skillID": gun.skill, "rseed": random.randrange(1 << 30), "targetID": player}, eid=enemy.eid)
        self.session.entity_call("Skill.RpcSkillTimelineAction", {
            "frameID": gun.frame, "skillID": gun.skill, "harmID": str(number), "cidList": [{KEY_ID: number}],
            "maxCount": enemy.shots, "curCount": enemy.shot, "isWarnFire": enemy.warns,
            **({"entityIDList": [player]} if gun.snipes else {"entitiesInfo": {player: {"visible": True}}})}, eid=enemy.eid)

    # ---- the player ----
    def show(self, **life):
        self.life.update(life)
        self.session.set_props(self.session.avatar_id, life)

    def heal(self, amount):
        if amount and amount > 0 and math.isfinite(amount) and not self.dead and self.life["hp"] < self.full["hp"]:
            self.show(hp=min(self.full["hp"], self.life["hp"] + amount))

    def hit(self, number):
        """A bullet of an enemy has hit the player. The shield catches it first."""
        enemy, now = self.bullets.pop(number, None), time.monotonic()
        if enemy is None or enemy.gun is None or self.dead or not self.life or not self.session.arrived or now < self.hurt:
            return
        damage = enemy.gun.damage * self.session.abilities.guard
        if not math.isfinite(damage) or damage < 0:
            return
        self.hurt = now
        caught = min(self.life["shield"], damage * SHIELD_RATE)
        left = damage - caught / SHIELD_RATE
        self.show(shield=self.life["shield"] - caught, hp=max(0.0, self.life["hp"] - left * HEALTH_RATE))
        if self.life["hp"] <= 0:
            # back to the last checkpoint of the mission, or to where no enemy saw him
            back = self.session.back
            if back is None:
                spot = self.session.enemies.safe
                if spot is None:
                    spot = getattr(self.session, "position", None)
                back = (spot, self.session.yaw) if spot is not None else self.session.way_back()
            self.die(enemy, back)

    def strength(self, weapon_id, level, explosion, prefab_id, hit, share=1.0):
        """What a hit of the player's weapon costs an enemy, and whether it was a precise one. share: of a blow with a sword."""
        _, bullet = weapon(weapon_id)
        amount = bullet.get("maxHitDamageMonster", 25.0) * better(weapon_id, level) * share
        if explosion:
            return bullet.get("maxExplosiveDamageMonster", 0.0) * better(weapon_id, level) * share, False
        near, far = bullet.get("hitRange", 0.0), bullet.get("maxDecayRange", 0.0)
        away = math.dist(self.session.position, hit.get(KEY_HIT_POS) or self.session.position)
        if near < far and away > near:  # CombatUtils._CalcWeaponHitDistanceRatio
            least = bullet.get("minDamageRatio", 1.0)
            amount *= max(least, 1 - (away - near) * (1 - least) / (far - near))
        part = hit.get(KEY_HIT_PART)
        weak = any(part == name or part in spot["activeBoneList"] for name, spot in weak_spots(prefab_id).items() if spot["isWeak"])
        return amount * (bullet.get("hitRatio", 1.0) if weak else 1.0), weak

    def tick(self, now):
        """Ten times a second: health and shield come back."""
        if self.dead or not self.life or not self.session.arrived:
            self.recovery_at = None
            return
        previous = self.recovery_at
        if previous is None or now > previous:
            self.recovery_at = now
        pos = self.session.position
        if pos is not None and pos[1] < self.depth:
            self.fall(*self.session.way_back())
            return
        # Health has the shorter delay. Most polls need no recovery work.
        if previous is None or now <= previous or now <= self.hurt + HEALTH_AFTER:
            return
        life, full = self.life, self.full
        if life["hp"] >= full["hp"] and (now <= self.hurt + SHIELD_AFTER or life["shield"] >= full["shield"]):
            return
        more = {}
        for name, after in (("hp", HEALTH_AFTER), ("shield", SHIELD_AFTER)):
            # A late poll may span the end of the delay. Only the portion
            # after that boundary counts, and only once per timestamp.
            ready = self.hurt + after
            if now > ready and life[name] < full[name]:
                elapsed = now - (previous if previous > ready else ready)
                more[name] = min(full[name], life[name] + self.recovery[name] * elapsed)
        if more:
            self.show(**more)

    def fall(self, position, yaw):
        """The player has fallen into an abyss, or drowned. He comes back there."""
        if not self.dead and self.session.arrived:
            self.show(hp=0.0, shield=0.0)
            self.die(None, (position, yaw))

    def die(self, enemy, back):
        self.dead, self.killer, self.back, self.recovery_at = True, enemy, back, None
        self.bullets.clear()
        self.session.abilities.leave()
        # DieActionInfoKey: without type, dir, zone and elementType DeadState fails. The client loads the surroundings
        # of rebornPosition while it counts down
        self.session.entity_call("State.Handle", STATE_DIE, {
            "fromEntityID": enemy.eid.decode() if enemy else "", "fallDead": enemy is None, "rebornPosition": list(back[0]),
            "type": 0, "dir": 0, "zone": "", "elementType": 0}, eid=self.session.avatar_id)

    def report(self):
        """The screen of the dead asks who it was: the enemy (MonsterPrefab) and its skill, or nobody."""
        who = {"skillID": self.killer.gun.skill, "elementType": 0, "killerInfo": {"id": self.killer.prefab_id}} if self.killer else {}
        self.session.entity_call("Revive.SyncDeadInfo", {"pve": True, **who}, eid=self.session.avatar_id)

    def revive(self):
        """The player has tapped the screen: back on his feet."""
        if self.dead and self.session.arrived and self.back is not None:
            position, yaw = self.back
            self.session.teleport(position, yaw)
            self.stand_up(yaw)

    def stand_up(self, yaw):
        self.hurt = time.monotonic() + SAFE
        if self.dead:
            self.dead, self.killer, self.back = False, None, None
            self.show(**self.full)
            self.session.entity_call("State.Handle", STATE_REBORN, {"direction": yaw, "pitchAngle": 0.0}, eid=self.session.avatar_id)
