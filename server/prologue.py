"""The first mission of a new player (dungeon 602201, docs/prologue.md): cutscenes, objectives and enemies.

The client only shows them: which cutscene comes next, what the objective is, where the enemies are, how much a
bullet hurts and when they are dead is the server's business. STORY is the script, one step after another; Prologue is
the part of GateSession that runs it. The places of the enemies are ours (the client does not have them): points
on the way that a player has walked over.
"""
import asyncio
import functools
import json
import math
import os
import random
import time

import abilities
import combat
import gate  # the module that imports this one: used only when a session runs

# UConst.LogicFlowCmd, USkillLiteContextKey.LogicContextKeyCode, UConst.StateCmdType, UConst.EtsTaskNodeType
CMD_START, CMD_EFFECT, CMD_HIT, CMD_SKILL = 1, 2, 3, 5
KEY_ID, KEY_BULLET = 1, 14  # in a CMD_EFFECT: its number, which a CMD_HIT repeats, and what was shot (BulletData)
KEY_FROM, KEY_DIRECTION = 106, 107  # in the CMD_EFFECT of a blow that flies: a position and a unit vector
KEY_SKILL = 10  # in a CMD_START
KEY_SHOT = 210  # in a CMD_SKILL: the number of the shot
KEY_BLAST = 71  # in a CMD_HIT: 1 the bullet itself, 2 its explosion. A grenade that lands on an enemy reports both
KEY_TARGET_ID, KEY_HIT_POS, KEY_HIT_WEAK, KEY_HIT_RATIO, KEY_ELEMENT_TYPE, KEY_SOURCE_TYPE, KEY_IS_KILLED = \
    21, 27, 40, 51, 87, 103, 168
STATE_SWITCH, STATE_DIE = 31, 50
NODE_TARGET_POS, NODE_KILL_MONSTER = 1, 4
CAMP_FALLEN, CAMP_FRIEND = 3, 204  # CampRelation; the players are 2
SHOOT_SKILL, MELEE_SKILL = 100001, 120003  # WeaponData.weaponSkillLiteID of the guns; ReliquaryData.activeSkill_3
JUMP_COOLDOWN = 1.5  # seconds until the second jump is ready again; ours (slotEnergyRate is 0 in the tables)
FLAMES_COOLDOWN = 13.0  # seconds (SkillLiteParamData 308_a2_01)
FLAMES_SKILL = 1792  # Wolf's Flames, the ability that comes with the sword (activeSkill_1 of Wolf)
JUMP_SKILL = 200002  # Const.DEFAULT_SKILL_DOUBLEJUMP_ID: the second jump, for everybody. The client looks up by itself which
# kind it is (ReliquaryData.jumpType 901, 902, 903: 200006, 200005, 200004), but only this one gets the button to work
FIRE_JUMP = 9  # UConst.FireTypeEnum.DOUBLE_JUMP
HEALTH = {"hp": 250.0, "maxhp": 250.0, "shield": 500.0, "maxshield": 500.0}  # as in the recording
GRENADE = 2210  # the bullet of the launcher
SWORD_DAMAGE, SWORD_REACH, SWORD_WIDTH = 276.0, 20.0, 2.5
FIST_DAMAGE, FIST_REACH = 60.0, 4.0

DREG, WRETCH, SHANK, VANDAL, ELITE, WALKER = (
    "Common_Fallen_Dreg_Pistol_Normal", "M1_Fallen_Wretch_Spear_Normal", "Common_Fallen_Shank_Pistol_Normal",
    "Common_Fallen_Vandal_Rifle_Normal", "Common_Fallen_Vandal_Rifle_Elite", "M1_Fallen_Walker_Multi_Parent_Base")
RIFLE, LAUNCHER = "aw01c01", "aw13c01"  # WeaponData: what the player finds on the way
SWORD = "relic308"  # the same: the sword; it is in the hands only while an ability needs it
BULLETS = {RIFLE: (37, 370), LAUNCHER: (6, 21)}  # in the magazine, in reserve
MILITIA = {"n2224": (-532.3, 101.0, 713.6), "n2225": (-524.9, 101.2, 720.9), "n2226": (-521.2, 103.5, 726.0),
           "n2227": (-525.1, 101.2, 717.2), "n2228": (-529.1, 101.2, 715.5)}


# Where the enemies of a post come from: the posts of the level script have it as an angle and a distance (capsuleModelBorn...).
# For those that walk it is the floor of the door
LEFT, RIGHT, SHUTTER, SIDE = (-471.5, 106.3, 586.0), (-526.0, 106.3, 585.5), (-538.3, 104.5, 759.5), (-571.7, 104.0, 731.7)
DOORS = {(-498.6, 98.6, 553.4): (-472.9, 108.5, 587.3), (-499.9, 98.6, 556.6): (-524.8, 109.5, 587.2),
         (-503.5, 98.9, 556.4): (-526.9, 108.8, 584.7), (-493.1, 99.1, 554.6): (-470.8, 108.0, 584.8),
         (-491.0, 97.7, 559.2): (-472.9, 108.5, 587.3), (-499.1, 97.7, 555.9): (-524.8, 109.5, 587.2),
         (-506.3, 97.7, 561.0): (-526.9, 108.8, 584.7), (-481.6, 104.3, 573.6): LEFT, (-483.3, 104.6, 576.0): LEFT,
         (-480.8, 105.2, 579.8): LEFT, (-487.4, 105.5, 583.4): LEFT, (-538.2, 102.0, 726.0): (-561.3, 108.9, 731.8),
         (-549.3, 103.0, 726.4): (-572.4, 110.0, 732.1), (-534.6, 104.6, 737.1): (-539.6, 110.0, 764.7),
         (-557.2, 102.5, 732.7): SIDE, (-543.6, 102.7, 747.1): SHUTTER,
         (-553.2, 103.8, 727.6): (-572.4, 110.0, 732.1), (-534.1, 105.6, 740.5): (-539.6, 110.0, 764.7)}


def checkpoint(step):
    """The checkpoint at a saved step, or the last one before it: STORY can have changed since the character was saved."""
    if type(step) is not int or step < 0:
        return 0
    for i in range(min(step, len(STORY) - 1), -1, -1):
        if "back" in STORY[i]:
            return i
    return 0


def door(place):
    """Where the enemy that belongs there comes from (a group stands around its post), or None: it is there already."""
    near = min(DOORS, key=lambda post: math.dist(post, place))
    if math.dist(near, place) > 2.5:
        return None
    x, y, z = DOORS[near]
    return x + place[0] - near[0] + random.uniform(-0.7, 0.7), y, z + place[2] - near[2] + random.uniform(-0.7, 0.7)


def some(number, prefab, place, yaw):
    """A group: side by side, 1.5 m apart."""
    x, y, z = place
    across = [(i - (number - 1) / 2) * 1.5 for i in range(number)]
    return [(prefab, (x + a * math.cos(math.radians(yaw)), y, z - a * math.sin(math.radians(yaw))), yaw) for a in across]


# The mission, one step after another. A step has one of
#   movie   a TimelineMovieData key; goes on when it is over
#   go      an objective text; goes on when the player is within `range` (4) metres of `at`
#   fight   an objective text; goes on when all `enemies` (prefab, place, direction[, hp]) are dead. `help`: others that
#           come when the first one has less than this share of its health, and leave when it is dead
# and before that, if it has them:
#   quest   the title of the objectives from here on
#   zev     the place the Ghost waits at
#   gun     a weapon the player finds
#   skill   an ability the player learns
#   back    where the player comes back after a fall (place, direction), and `floor`, the height that counts as one
#   militia the soldiers of Haven appear
# The places are those of the client's own level script of this mission (`Resurrection`, see docs/prologue.md); the
# client's copy names the groups and their order, but not how many enemies each has: that is ours, so that the sum is that
# of DungeonMonstersData.
STORY = [
    {"movie": "iec_m1_intro_new", "back": ((-148.9, 111.4, 384.9), -1.314), "floor": 95},
    {"quest": "Resurrection", "go": "Follow Zev out of the library.", "at": (-157.9, 113.2, 373.8), "zev": (-157.9, 113.2, 373.8)},
    {"go": "Follow Zev out of the library.", "at": (-157.7, 113.4, 334.8), "zev": (-157.5, 115.0, 325.5)},
    {"go": "Pick up the soldier's weapon.", "at": (-163.5, 113.4, 315.5), "back": ((-157.5, 113.4, 334.6), -0.157)},
    {"movie": "cj_m1_ghostsaomiaonaqiang"},
    {"go": "Find a way out of the library.", "at": (-182.5, 117.5, 299.5), "gun": RIFLE, "zev": (-186.7, 118.6, 294.3)},
    {"quest": "Escape", "fight": "Defeat the Fallen.", "back": ((-182.5, 117.5, 299.5), -5.518),
     "enemies": [(DREG, (-193.1, 117.6, 285.4), 51), (DREG, (-193.3, 117.7, 283.1), 39)]},
    {"fight": "Defeat the Fallen.", "enemies": [
        (DREG, (-213.0, 113.5, 257.0), -72), (DREG, (-218.6, 114.3, 260.4), 69), (DREG, (-223.6, 115.3, 261.9), 68),
        (DREG, (-227.8, 115.9, 261.9), 60)]},
    {"go": "Follow Zev.", "at": (-261.4, 123.9, 294.8), "zev": (-256.6, 124.3, 307.8)},
    {"movie": "iec_m1_ghost_yangtai"},
    {"go": "Find a way out of the library.", "at": (-314.5, 111.7, 255.5), "back": ((-264.5, 122.2, 304.2), -3.056)},
    {"go": "Jump across the gap.", "at": (-293.3, 121.1, 225.1), "range": 6, "back": ((-316.3, 112.2, 258.5), -0.57), "floor": 106},
    {"go": "Jump across the gap.", "at": (-292.1, 123.9, 194.7), "range": 6},
    {"go": "Jump across the gap.", "at": (-328.1, 133.0, 181.8), "range": 7, "back": ((-293.9, 125.2, 185.1), -4.488)},
    {"fight": "Defeat the Fallen blocking your way.", "back": ((-335.0, 130.4, 168.5), -5.808), "floor": 100,
     "enemies": [(WRETCH, (-357.2, 133.1, 133.1), 87), *some(2, WRETCH, (-377.7, 133.0, 142.6), 97)]},
    {"fight": "Defeat the Fallen blocking your way.", "enemies": [
        (WRETCH, (-407.3, 133.2, 141.6), 81), (WRETCH, (-407.4, 133.1, 144.2), 90), (DREG, (-428.0, 133.4, 135.7), 93),
        (DREG, (-450.0, 133.2, 135.4), -1)]},
    {"fight": "Defeat the Fallen blocking your way.", "enemies": [
        (VANDAL, (-448.2, 125.8, 158.0), 0), (DREG, (-450.9, 125.7, 167.4), 104)]},
    {"go": "Leave the library.", "at": (-450.0, 125.6, 178.0), "zev": (-450.1, 127.4, 154.9),
     "back": ((-449.9, 125.6, 174.1), -2.934)},
    {"quest": "The Old City", "go": "Traverse the urban district of the Old City.", "at": (-477.6, 121.1, 258.4), "range": 8,
     "zev": (-430.8, 119.1, 255.9)},
    {"go": "Take the grenade launcher.", "at": (-546.8, 125.1, 267.5), "back": ((-507.3, 118.6, 266.1), -4.72)},
    {"movie": "cj_m1_wanjiajianliudan"},
    {"fight": "Defeat the Fallen.", "gun": LAUNCHER, "back": ((-546.3, 125.1, 267.2), -3.091), "floor": 88, "enemies": [
        (DREG, (-554.0, 114.0, 297.7), 177), (DREG, (-558.7, 103.6, 316.0), 165), (VANDAL, (-559.3, 103.7, 318.0), 143)]},
    {"fight": "Defeat the Fallen.", "back": ((-558.5, 104.8, 332.0), -3.006), "enemies": [
        (DREG, (-549.5, 97.4, 363.5), -106), (VANDAL, (-554.2, 97.5, 355.4), -179), (SHANK, (-556.2, 98.5, 355.4), -179),
        *some(2, SHANK, (-551.4, 98.5, 354.6), -147)]},
    {"go": "Traverse the urban district of the Old City.", "at": (-540.7, 96.0, 431.7), "range": 7,
     "back": ((-550.0, 99.5, 378.1), -2.957)},
    {"fight": "Traverse the concert hall.", "back": ((-542.2, 96.0, 473.2), -2.588), "enemies": [
        *some(2, WRETCH, (-533.1, 96.4, 497.7), 173), *some(2, WRETCH, (-531.0, 96.4, 497.5), 173)]},
    {"go": "Traverse the concert hall.", "at": (-499.4, 102.7, 522.6), "range": 6},
    {"go": "Wait for Zev to examine the dead Lightbearer.", "at": (-498.6, 97.1, 543.2), "zev": (-498.7, 98.5, 543.6),
     "back": ((-499.6, 100.3, 513.7), -3.006)},
    {"movie": "cj_m1_ghostsaomiaobajian"},
    {"movie": "iec_m1_wanjiabajian_new"},
    {"fight": "Defeat the incoming Fallen.", "skill": FLAMES_SKILL, "enemies": [
        (SHANK, (-491.0, 97.7, 559.2), -152), (SHANK, (-499.1, 97.7, 555.9), 178), (SHANK, (-506.3, 97.7, 561.0), 157)]},
    {"fight": "Defeat the incoming Fallen.", "enemies": [
        *some(3, SHANK, (-498.6, 98.6, 553.4), -174), *some(3, SHANK, (-499.9, 98.6, 556.6), -179)]},
    {"fight": "Defeat the incoming Fallen.", "enemies": [
        *some(3, SHANK, (-503.5, 98.9, 556.4), 157), *some(3, SHANK, (-493.1, 99.1, 554.6), -130)]},
    {"fight": "Defeat the incoming Fallen.", "enemies": [
        (DREG, (-481.6, 104.3, 573.6), -164), (DREG, (-483.3, 104.6, 576.0), -160), (VANDAL, (-480.8, 105.2, 579.8), -164),
        (ELITE, (-487.4, 105.5, 583.4), -164)]},
    {"go": "Head toward Haven.", "at": (-499.0, 106.9, 603.6), "range": 6},
    {"go": "Head toward Haven.", "at": (-517.9, 100.2, 700.1), "range": 8, "back": ((-499.2, 106.8, 607.3), -3.026), "militia": True},
    {"quest": "Help the militia", "fight": "Help the Haven militia.", "back": ((-518.5, 97.6, 700.7), -3.673), "enemies": [
        (DREG, (-531.8, 101.2, 724.1), 149), (DREG, (-537.6, 100.7, 721.4), 108), *some(4, SHANK, (-538.2, 102.0, 726.0), 136),
        (ELITE, (-535.8, 100.4, 722.3), 143)]},
    {"fight": "Destroy the Fallen Walker.", "enemies": [(WALKER, (-550.8, 102.6, 742.2), 140, 5000.0)], "help": [
        (0.9, [*some(3, SHANK, (-549.3, 103.0, 726.4), 88), *some(3, SHANK, (-534.6, 104.6, 737.1), 157),
               *some(2, WRETCH, (-557.2, 102.5, 732.7), 108), *some(2, WRETCH, (-543.6, 102.7, 747.1), 177)]),
        (0.5, [(ELITE, (-553.3, 102.3, 725.3), 172), (ELITE, (-537.1, 102.7, 739.6), 172),
               *some(3, SHANK, (-553.2, 103.8, 727.6), 172), *some(3, SHANK, (-534.1, 105.6, 740.5), 172)])]},
    {"movie": "iec_m1_outro_new"},
]


def table(name):
    return combat.table(name)


def skills(ids=(SHOOT_SKILL, MELEE_SKILL), later=(), buttons={}):
    """The skills of the player and the buttons (slots) they are on. SkillLite_skillData maps a skill id to its record,
    Slot_slotData the fire type (UConst.FireTypeEnum: 0 shoot, 1 melee, 9 jump, 3 super, 50 and up the abilities) to
    the skill of that button; without slot 0 there is no fire button. `later`: skills
    the player learns on the way (Prologue.learn); their slots are there from the start, without a skill. buttons: skill ->
    button (UConst.UIEnum), if it is not the one in the table."""
    info = table("SkillLite/SkillInfo")
    data, slots = {}, {}
    for skill in (*ids, JUMP_SKILL, *later):
        conf = info.get(str(skill))
        if conf is None:
            continue
        kind, full = conf.get("FireType", 0), float(conf.get("maxEnergy", 0))
        learnt = skill not in later
        # what the button gets back every second; the client adds it by itself. Without it there is only one double jump
        rate = full / ({FLAMES_SKILL: FLAMES_COOLDOWN, JUMP_SKILL: JUMP_COOLDOWN}.get(skill) or abilities.number(conf.get("cd")) or math.inf)
        data[skill] = {"skillID": skill, "enable": True, "button": buttons.get(skill, conf.get("buttonEnum", 0)), "servercid": 0, "cid": 0, "args": {}}
        slots[kind] = {"fireType": kind, "skillID": skill if learnt else 0, "curEnergy": full, "maxEnergy": full,
                       "useEnergy": float(conf.get("useEnergy", 0)), "rateData": {"base": {"rate": rate, "endTime": -1.0}}, "refreshTime": 0.0,
                       "disable": False, "forbid": False, "stopRecover": False}
    return {"SkillLite_skillData": data, "Slot_slotData": slots, "Role_showJump": True, "doubleJumpEnable": True} if data else {}


def magazine(weapon):
    """Bullets in the magazine and in reserve."""
    return BULLETS.get(weapon) or combat.magazine(weapon)


def hits_in(data):
    """The records of a CMD_HIT that name a target, wherever they are (one bullet, several, an explosion)."""
    if isinstance(data, dict):
        if isinstance(data.get(KEY_TARGET_ID), str):
            yield data
        else:
            for value in data.values():
                yield from hits_in(value)
    elif isinstance(data, list):
        for value in data:
            yield from hits_in(value)


class Prologue:
    """Part of GateSession. Its state is made by prologue_init."""

    # A delayed restore selects an index before that step accepts completions.
    _step_owner = None

    def prologue_init(self):
        self.monsters = {}  # enemies: entity id -> hp
        self.marked = None  # the enemy the mark is on
        self.full = {}  # and at the beginning
        self.places = {}  # where each one stands (they do not walk)
        self.grenades = set()  # the numbers of those in the air
        self.position, self.yaw = None, 0.0  # where the player is, and which way he looks
        self.step = -1
        self.node = None  # id of the objective on screen
        self.zev = None  # his entity
        self.zev_at = None
        self.quest = ""
        self.fight = []  # the enemies of this step
        self.helpers, self.to_come = [], []  # and the `help` that has come, and that has not
        self.back, self.floor = None, -1000.0
        self.frozen = False
        self.fell = 0.0  # when that was
        self.slot, self.ammo = "", {}  # the weapon in the hands; slot -> [uid, weapon, bullets loaded, in reserve]
        self.weapons = {}  # those the player owns: uid -> record
        self.shot = 0  # the number of the player's last shot
        self.equipped = {}  # slot -> (uid, weapon)

    # ---- the story ----
    def _active_prologue(self):
        # Late callbacks can outlive the role screen or a replacement of the same role.
        return (self.avatar.get("login_step") == gate.LOGIN_STEP_M1
                and gate.DB.data["avatars"].get(self.avatar.get("roleid")) is self.avatar)

    def _save_progress(self, number):
        """Commit before retiring the current objective. None means the role screen."""
        avatar = self.avatar
        previous = avatar.copy()
        if number is None:
            avatar["login_step"] = gate.LOGIN_STEP_M2DONE
            avatar.pop("prologue_step", None)
        else:
            avatar["prologue_step"] = number
        try:
            gate.DB.save()
        except BaseException:
            # Keep the object held by the session, including for later unrelated saves.
            avatar.clear()
            avatar.update(previous)
            raise

    def next_step(self, number=None, *, restoring=False):
        """Go on to the next step of STORY (or to step `number`)."""
        number = self.step + 1 if number is None else number
        if type(number) is not int or number < 0:
            return
        if number >= len(STORY):
            self.finish()
            return
        if not self._active_prologue():
            return
        step = STORY[number]
        if "back" in step and (not restoring or self.avatar.get("prologue_step") != number):
            self._save_progress(number)
        self._retire_step()
        self.step = number
        self.quest = step.get("quest", self.quest)
        self.back, self.floor = step.get("back", self.back), step.get("floor", self.floor)
        self.log(f"prologue: step {self.step} {json.dumps(step)[:200]}")
        if "back" in step:  # a checkpoint fills the reserve
            for slot, ammo in self.ammo.items():
                ammo[3] = magazine(ammo[1])[1]
                self.show_ammo(slot)
        if "zev" in step:
            self.move_zev(step["zev"])
        if "gun" in step:
            self.give_weapon(step["gun"])
        if "skill" in step:
            self.learn(step["skill"])
            self.frozen = True
        if "militia" in step:
            self.create_militia()
        if "movie" in step:
            self.play_movie(step["movie"])
        elif "go" in step:
            self.start_node(NODE_TARGET_POS, self.quest, step["go"], step["at"], step.get("range", 4))
        elif "fight" in step:
            self.fight, self.to_come = self.enter(step["enemies"]), list(step.get("help", []))
            self.mark_enemy()
        self._step_owner = self.avatar
        self.later(step.get("timeout", 300 if "movie" in step else 0), self.step, self.next_step)

    def enter(self, enemies):
        """The enemies of a fight, with the health of the tables."""
        scene, level = self.combat.scene, self.combat.level
        staged = []
        for prefab, place, yaw, *hp in enemies:
            resolved = hp or [combat.health(prefab, scene, level)]
            combat.gun(prefab, scene, level)
            staged.append((prefab, place, yaw, resolved))
        return [self.enemies.add(prefab, place, yaw, *hp, door=door(place))
                for prefab, place, yaw, hp in staged]

    def _step_open(self):
        return 0 <= self.step < len(STORY) and self._step_owner is self.avatar

    def _retire_step(self):
        # Keep the current objective and its helpers available if the write fails.
        if self._step_open() and "movie" in STORY[self.step]:
            self.set_attr(self.avatar_id, ["Movie_curMovie", "movieID"], "")
        self._step_owner = None
        self.end_node()
        self.unfreeze()
        for monster in self.helpers:
            self.remove_entity(monster)
        self.helpers, self.to_come = [], []

    def unfreeze(self):
        """The scene of the sword leaves the player frozen, holding it, until the server says otherwise: the first
        use of the ability does (the client's OnMontageFreeze cue and Movie.FreezeTime)."""
        if self.frozen:
            self.frozen = False
            self.entity_call("Movie.FreezeTime", False, eid=self.avatar_id)

    def finish(self):
        """The mission is over: the player logs in again and gets the role screen. The client does it by itself when
        it is put out for this reason (UConst.AvatarKickoutReason, LoginManager.OnUnDoneAvatarLogin)."""
        if not self._active_prologue():
            return
        self._save_progress(None)
        self._retire_step()
        self.step = len(STORY)
        self.log("prologue: end of the story")
        self.entity_call("OnKickout", "M2Done", eid=self.avatar_id)

    def _schedule(self, seconds, step, what):
        """A timer belongs to the active role and checkpoint that scheduled it."""
        avatar = self.avatar
        checkpoint = avatar.get("prologue_step")

        def run():
            if (self.step == step and self.avatar is avatar
                    and avatar.get("prologue_step") == checkpoint
                    and self._active_prologue()):
                what()

        asyncio.get_running_loop().call_later(seconds, run)

    def later(self, seconds, step, what):
        """A timer belongs to the role and checkpoint that scheduled it."""
        if seconds:
            self._schedule(seconds, step, what)

    def play_movie(self, movie):
        """The client listens to the fields of Movie_curMovie, not to the property. movieType 0 is a TimelineMovieData key."""
        self.set_attr(self.avatar_id, ["Movie_curMovie", "movieType"], 0)
        self.set_attr(self.avatar_id, ["Movie_curMovie", "movieID"], movie)

    def cs_Movie__PlayMontageOver(self, eid, movie, *rest):
        if movie and self._step_open() and STORY[self.step].get("movie") == movie:
            self.next_step()

    def start_node(self, kind, title, text, position, reach):
        """An objective: its text on the left and its mark in the world."""
        self.node = f"prologue{self.step}"
        self.entity_call("Task.StartEtsTaskNode", self.node, kind, {
            "taskTitle": title, "nodeTitle": text, "nodeDesc": text, "style1_type": "Text",
            "targetType": 1, "position": list(position), "shapeType": 1, "range": reach, "guideModType": 1}, {}, eid=self.avatar_id)

    def resume(self, number):
        """Go on from a checkpoint after a new login, with what the player had found by then."""
        if not self._active_prologue():
            return
        saved = self.avatar.get("prologue_step")
        # A story edit can move a saved index between checkpoints. Accept only
        # the current checkpoint at or immediately before that index.
        if (type(saved) is not int or type(number) is not int or not 0 <= number < len(STORY)
                or number > saved or "back" not in STORY[number]
                or (number != saved and checkpoint(saved) != number)):
            return
        self._step_owner = None
        self.step, wait = number, 0
        for step in STORY[:number]:
            self.quest = step.get("quest", self.quest)
            self.back, self.floor = step.get("back", self.back), step.get("floor", self.floor)
            self.zev_at = step.get("zev", self.zev_at)
            if "gun" in step:  # one after the other: each has to be drawn
                self._schedule(wait, number, functools.partial(self.give_weapon, step["gun"]))
                wait += 4
            if "skill" in step:
                self.learn(step["skill"])
            if "militia" in step:
                self.create_militia()
        if self.zev_at and "zev" not in STORY[number]:
            self.move_zev(self.zev_at)
        self.later(wait or 0.1, number, functools.partial(self.next_step, number, restoring=True))

    def create_militia(self):
        for name, place in MILITIA.items():
            self.create_person(name, place)

    def mark_enemy(self):
        """The mark of a fight is on the first enemy that is alive."""
        alive = [m for m in self.fight if self.monsters.get(m, 0) > 0]
        if alive and alive[0] != self.marked:
            self.end_node()
            self.marked = alive[0]
            enemy = self.enemies.find(self.marked)
            self.start_node(NODE_TARGET_POS, self.quest, STORY[self.step]["fight"],
                            enemy.post if enemy and enemy.post else self.places[self.marked], 1)

    def end_node(self):
        if self.node:
            self.entity_call("Task.EndEtsTaskNode", self.node, True, eid=self.avatar_id)
            self.node = None

    def cs_Task__TryFinishEtsTaskNode(self, eid, node, *rest):
        if node and node == self.node and self._step_open() and "go" in STORY[self.step]:
            self.next_step()

    def on_game_update_pos_info(self, f):
        """Ten times a second while the player moves: {1: id, 2: PositionInfo {4: Vector3, 5: Vector3, the direction}}."""
        if f.get(1, [None])[0] != self.avatar_id or not self.arrived:  # on the way, it is a position in the old place
            return
        info = gate.pb_parse(f[2][0])
        if 4 not in info:
            return
        at = gate.pb_parse(info[4][0])
        self.position = (gate.pb_float(at[1][0]) if 1 in at else 0.0,
                         gate.pb_float(at[2][0]) if 2 in at else 0.0,
                         gate.pb_float(at[3][0]) if 3 in at else 0.0)
        self.yaw = gate.pb_float(yaw[1][0]) if 5 in info and 1 in (yaw := gate.pb_parse(info[5][0])) else 0.0
        if os.environ.get("DRGATE_CONSOLE"):
            self.log(f"position {self.position} {self.yaw}")
        if self.position[1] < self.floor and self.back and time.monotonic() > self.fell + 2:
            self.log("prologue: fell, back to the last checkpoint")
            self.fell = time.monotonic()
            self.teleport(*self.back)
        elif self._step_open():
            step = STORY[self.step]
            if "go" in step and math.dist(self.position, step["at"]) < step.get("range", 4):
                self.next_step()

    def teleport(self, position, yaw=0.0):
        self.position, self.arrived = tuple(position), False
        self.entity_call("OnTeleportIn", self.spaceno, self.space_id, list(position), yaw, 0.0, {}, eid=self.avatar_id)

    def give_weapon(self, weapon):
        """The player finds a weapon (WeaponData key) and draws it. Both are in the backpack from the start and their
        slots are there but empty: a slot is an element of a map, sent as such (PropItem oper 8)."""
        uid = f"{self.avatar['roleid']}w{(RIFLE, LAUNCHER).index(weapon) + 1}"
        slot = "energy" if weapon == LAUNCHER else "kinetic"
        self.set_attr(self.avatar_id, ["Equip_weaponUid", slot], uid)
        self.slot, self.ammo[slot] = slot, [uid, weapon, *magazine(weapon)]
        self.show_ammo(slot)
        self.draw(slot)

    def draw(self, slot):
        """The player takes a weapon into his hands. His body and hands appear with the first one too."""
        self.entity_call("State.Handle", STATE_SWITCH, {"slot": slot, "withAction": True, "sync": True,
                                                        "weaponID": self.ammo[slot][1]}, eid=self.avatar_id)

    def arm(self):
        """Full magazines for the weapons the player has, when he comes to a place or back to life."""
        for slot, (uid, weapon) in self.equipped.items():
            self.ammo[slot] = [uid, weapon, *magazine(weapon)]
            self.show_ammo(slot)

    def take(self, slot, uid):
        """Another weapon in this slot."""
        self.equipped[slot] = uid, self.weapons[uid]["weaponID"]
        if self.ammo:  # they are loaded, so this is not Haven
            self.ammo[slot] = [*self.equipped[slot], *magazine(self.equipped[slot][1])]
            self.show_ammo(slot)
            if slot == self.slot:
                self.draw(slot)

    def learn(self, skill):
        """A new ability: its button gets it (see `later` of skills). It comes with the sword."""
        self.set_attr(self.avatar_id, ["Equip_weaponUid", "superability"], f"{self.avatar['roleid']}w3")
        for kind, slot in skills([skill])["Slot_slotData"].items():
            self.set_attr(self.avatar_id, ["Slot_slotData", kind], slot, gate.PROP_AMAP)

    def more_ammo(self, kind):
        """Another magazine for the weapons with this ammoType (WeaponData): 1 primary, 3 heavy."""
        for slot, ammo in self.ammo.items():
            if table("WeaponData").get(ammo[1], {}).get("ammoType", 1) == kind:
                size, reserve = magazine(ammo[1])
                ammo[3] = min(ammo[3] + size, reserve)
                self.show_ammo(slot)

    def show_ammo(self, slot, reloaded=False):
        """The bullets of a weapon, as the live server tells the client. Those in the magazine (bulletNumMask) come with the
        number of the last shot (<< 10): the client counts by itself and is ahead, so it leaves out older news. After a
        reload they are negative. ammoNum: those in reserve."""
        uid, _, loaded, reserve = self.ammo[slot]
        self.set_attr(self.avatar_id, ["Backpack_weaponData", uid, "bulletNumMask"], -loaded if reloaded else self.shot << 10 | loaded)
        self.set_attr(self.avatar_id, ["Backpack_weaponData", uid, "ammoNum"], reserve)

    def cs_Weapon__OnSetWeapon(self, eid, slot, *rest):
        self.slot = slot
        self.set_props(self.avatar_id, {"Weapon_usingSlot": slot})  # what he has in his hands again after a Super
        if self.step < 0 and slot in self.equipped:
            self.abilities.hold(self.equipped[slot][1])

    def cs_Weapon__OnReloadEnd(self, eid, slot, *rest):
        if slot in self.ammo:
            _, weapon, loaded, reserve = self.ammo[slot]
            taken = min(magazine(weapon)[0] - loaded, reserve)
            self.ammo[slot][2:] = loaded + taken, reserve - taken
            self.show_ammo(slot, reloaded=True)

    def create_person(self, prefab_id, position, yaw=0.0, **props):
        prefab = table("BasePrefab/NpcPrefab")[prefab_id]
        eid = self.create_in_space("Npc", dict(prefab.get("Property", {}), prefabID=prefab_id, rotation=[0.0, yaw, 0.0], **props), position)
        self.people.add(eid)
        return eid

    def move_zev(self, position):
        if self.zev:
            self.remove_entity(self.zev)
        self.zev = self.create_person("NPC_Zev", position, npcNickName="3757510135")

    # ---- combat ----
    def create_monster(self, prefab_id, position, yaw=0.0, hp=100.0, camp=CAMP_FALLEN):
        """An enemy (MonsterPrefab). Its weapons have to be listed, or the client reports an error. It stays
        hidden until its state (State.SyncStateData) has Alive."""
        prefab = table("BasePrefab/MonsterPrefab")[prefab_id]
        weapons = {w: {"weaponID": w, "isShow": True, "attachBone": "", "exoticResonance": {}} for w in prefab.get("weaponIDList", [])}
        eid = self.create_in_space("Monster", dict(prefab["Property"], prefabID=prefab_id, hp=hp, maxhp=hp, level=self.combat.level, camp=camp,
                                                   rotation=[0.0, yaw, 0.0], Weapon_weapons=weapons,
                                                   finalValue={"maxHP": hp},  # for its health bar
                                                   combatSceneId=self.combat.scene, WeakSpot_weakSpotData={
                                                       name: {"weakSpotName": name, "state": spot["initialState"]}
                                                       for name, spot in combat.weak_spots(prefab_id).items()}), position)
        self.monsters[eid] = self.full[eid] = hp
        self.places[eid] = position
        return eid

    def monster_state(self, eid, who):
        # Dead monsters stay registered until their delayed removal.
        if self.monsters.get(who, 0) <= 0:
            return
        self.entity_call("State.SyncStateData", eid.decode(), dict(
            activeStateKeys=["LowerIdle", "Alive"], activeStateParams={}, suspendStateKeys=[], suspendStateParams={},
            subActiveStateKeys=[], subActiveStateParams={}, subSuspendStateKeys=[], subSuspendStateParams={}), eid=who)

    def cs_SkillLite__HandleTotalSkillLiteEventFromRPC(self, eid, events, *rest):
        """What the player's skills did (SkillLiteComponent.rpcCache): [[owner, command, data], [command, data]...].
        A bullet that lands is CMD_HIT with the list of what it hit; the sword and the fist name nobody (strike).
        The bullets of the enemies are here too (combat.py). An event without an owner has that of the one before."""
        owner = None
        for *who, command, data in events:
            owner = who[0] if who else owner
            if owner != self.avatar_id.decode():
                if command == CMD_HIT and any(hit[KEY_TARGET_ID] == self.avatar_id.decode() for hit in hits_in(data)):
                    self.combat.hit(data.get(KEY_ID))
                continue
            if command == CMD_START and data.get(KEY_SKILL) == FLAMES_SKILL:
                self.unfreeze()
            if command == CMD_START and data.get(KEY_SKILL) != JUMP_SKILL:
                self.abilities.cast(data.get(KEY_SKILL), data.get(KEY_ID))
            if command == CMD_EFFECT:
                self.abilities.spell(data)
            if self.step >= 0 and command == CMD_START and data.get(KEY_SKILL) == MELEE_SKILL and self.position:
                self.strike(self.position, (0.0, 0.0, 0.0), 0.0, FIST_REACH, FIST_DAMAGE, 1)
            if self.step >= 0 and command == CMD_EFFECT and KEY_FROM in data and KEY_DIRECTION in data:  # the flames of the sword
                self.strike(data[KEY_FROM], data[KEY_DIRECTION], SWORD_REACH, SWORD_WIDTH, SWORD_DAMAGE)
            if command == CMD_EFFECT and (data.get(KEY_BULLET) == GRENADE or combat.explodes(data.get(KEY_BULLET))):
                self.grenades.add(data.get(KEY_ID))
            if command == CMD_SKILL and KEY_SHOT in data and self.slot in self.ammo:
                self.shot = data[KEY_SHOT]
                self.ammo[self.slot][2] = max(0, self.ammo[self.slot][2] - 1)
                self.show_ammo(self.slot)
            if command == CMD_HIT:
                grenade = data.get(KEY_ID) in self.grenades and data.get(KEY_BLAST) != 1
                for hit in hits_in(data):
                    monster = hit[KEY_TARGET_ID].encode()
                    if self.step >= 0:  # in the mission, where the sword and the fist are a strike
                        if data.get(KEY_ID) not in self.abilities.spells:
                            self.shoot(monster, hit, grenade)
                    else:
                        share = self.abilities.hit(data.get(KEY_ID), monster, hit)
                        if share:
                            self.shoot(monster, hit, grenade, share)

    def shoot(self, monster, hit, grenade, share=1.0):
        if self.slot in self.ammo and (enemy := self.enemies.find(monster)):
            uid, weapon, *_ = self.ammo[self.slot]
            level = self.weapons.get(uid, {}).get("level", 1)
            self.damage(monster, hit, *self.combat.strength(weapon, level, grenade, enemy.prefab_id, hit, share))

    def strike(self, start, direction, length, width, amount, most=None):
        """A blow the client leaves to the server: it hurts the enemies (the `most` nearest) that are less than
        `width` away from the line of that length."""
        reached = []
        for monster, place in self.places.items():
            body = (place[0], place[1] + 1.0, place[2])
            along = max(0.0, min(length, sum((b - s) * d for b, s, d in zip(body, start, direction))))
            away = math.dist(body, [s + d * along for s, d in zip(start, direction)])
            if self.monsters.get(monster, 0) > 0 and away < width:
                reached.append((along + away, monster, body))
        for _, monster, body in sorted(reached)[:most]:
            self.damage(monster, {KEY_HIT_POS: list(body)}, amount)

    def damage(self, monster, hit, amount, weak=False):
        hp = self.monsters.get(monster, 0)
        if hp <= 0:
            return
        hp = self.monsters[monster] = max(0.0, hp - amount)
        self.set_props(monster, {"hp": hp})
        info = {KEY_HIT_POS: hit.get(KEY_HIT_POS), KEY_HIT_WEAK: weak, KEY_HIT_RATIO: 1.0, KEY_SOURCE_TYPE: 1,
                KEY_ELEMENT_TYPE: 0, KEY_IS_KILLED: hp <= 0}
        self.entity_call("Behavior.ShowDamageHintList", [[monster.decode(), info, amount]], eid=self.avatar_id)
        if hp > 0 and monster in self.fight[:1] and self.to_come and hp < self.to_come[0][0] * self.full[monster]:
            self.helpers += self.enter(self.to_come[0][1])
            self.to_come.pop(0)
        if hp <= 0:
            if self.step < 0 and (enemy := self.enemies.find(monster)):
                self.more_ammo(1)
                self.rewards.leave(enemy.prefab_id, self.places[monster])
            # DieActionInfoKey: without type, dir, zone and elementType DeadState.NormalDead fails
            self.entity_call("State.Handle", STATE_DIE, {"fromEntityID": self.avatar_id.decode(), "type": 0, "dir": 0,
                                                         "zone": "", "elementType": 0}, eid=monster)
            asyncio.get_running_loop().call_later(6, self.remove_entity, monster)
            step = STORY[self.step] if 0 <= self.step < len(STORY) else {}
            if "fight" in step and monster in self.fight:
                self.mark_enemy()
                if not any(self.monsters.get(m, 0) > 0 for m in self.fight):
                    self.later(1.5, self.step, self.next_step)

    def remove_entity(self, eid):
        """An entity of the place leaves it."""
        guid = self.guids.pop(eid, None)
        self.in_space.pop(eid, None)
        self.monsters.pop(eid, None)
        self.full.pop(eid, None)
        self.places.pop(eid, None)
        self.people.discard(eid)
        if guid:
            self.call("update_aoi_guid", gate.pb_field(1, self.guids[self.avatar_id]) + gate.pb_field(5, guid))

    # ---- experiments ----
    def console(self, kind, args):
        """A line of DRGATE_CONSOLE (see cs_System__ClientKeepAlive)."""
        if kind == "monster":
            self.log(f"console: monster {self.enemies.add(*args).decode()}")
        elif kind == "kill":  # the enemies of this step
            for monster in self.fight:
                self.damage(monster, {}, 1e9)
        elif kind == "skill":
            self.learn(*args)
        elif kind == "set":
            setattr(self, *args)
        elif kind == "ammo":  # start again with full magazines
            self.slot, self.ammo = "kinetic", {}
            for weapon in args[0]:
                self.give_weapon(weapon)
        elif kind == "step":
            self.next_step(*args)
        elif kind == "zev":
            self.move_zev(args)
        elif kind == "teleport":  # position, yaw
            self.teleport(*args)
        elif kind == "travel":  # map, position, yaw: the same with the loading screen, for places farther away
            self.enter_space(*args)
        elif kind == "quest":  # the client loads the script of this quest, for tools/livetable.py
            self.quests.load(*args)
        else:
            raise ValueError(kind)
