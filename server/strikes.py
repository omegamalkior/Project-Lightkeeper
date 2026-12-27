"""Strikes (issue #65, docs/strikes.md): dungeons with objectives, waves of enemies, doors, a boss and a chest.

The client has a level script for each: what stands in the strike, and where. Its course was known to the live server alone:
which group of enemies comes when, who belongs to it, and when a door opens. COURSES has the course of the strikes that we
have a recording of. The names in it are those of the level script, which has the places (runtime/levels, made by
tools/gamedata.py from the user's own copy)."""
import collections
import functools
import itertools
import json
import math
import os
import random
import time

import bounties
import bulwark
import combat
import cordon
import enemies
import gate
import legacy
import leviathan
import missions
import prey
import prologue
import rewards
import trove

JUMPS, WALKS = 3, 4  # UConst.BornInfo: an enemy goes to an edge and jumps down, or walks through a door
OPEN, SHUT = 1, 0  # Status_state of an EffectDoor
READY, DONE = 1 << 20, 3 << 20  # Status_state of a terminal (InteractEntityState): it can be used, or not any more
CARRY = "10001"  # SkillLiteTransformData: the player carries an orb. It is a weapon that he holds instead of his own
HAND = "temporary_weapon"  # its slot
CLOSED, OPENED = 2 << 16, 3 << 16  # Status_state of a chest
FILM = 60.0  # seconds after which the strike begins even if the client does not say that the film is over
HAVEN, LEAVE = 100101, 220.0  # the space; seconds until the client leaves a strike by itself
FAR = 40.0  # metres: the player would not see a chest that is farther away
IDLE, MATCHING, CONFIRMING, STARTING, PLAYING, FOUND = 0, 1, 2, 4, 5, 12  # UConst.ActivityStateEnum
FEW, ENOUGH = 1, 3  # UConst.MatchStatus: how many others want to play. With few, the client asks whether to post something
CONFIRM = 15.0  # seconds that the player has to say that he is ready
SEARCH = {"confirmTime": 0.0, "matchCount": 0, "isMatchStart": 0, "avatarState": {}, "confirmDict": {}}  # there is none (Match_...)
NOT_OPEN = 15  # MatchStatusCode.GAMEPLAY_TIME_LOCK
# Metres around the middle of an area: so near is a player who has come there. The client does not have the sizes. These are
# from the recording, by where the player was when it happened, the usual one and that of radar_b1_show are ours
RANGE, HEIGHT = 10.0, 12.0
WIDE = {"radar_b1_show": (20.0, 12.0), "radar_b1_5": (23.5, 12.0), "radar_b1_2_4": (12.0, 12.0), "radar_toB3": (20.0, 12.0),
        "boss表演雷达": (11.0, 12.0), "Radar_L4start": (25.0, 25.0),
        "伤害电流": (30.0, 8.0), **{f"伤害毒水{i}": (45.0, 10.0) for i in range(1, 8)}}
HURT = 150.0  # what the floor of a "hurts" area costs every half second. It is ours

FALLEN = "Common_Fallen_"
DREG, DREG2, SHANK = FALLEN + "Dreg_Pistol_Normal", FALLEN + "Dreg_Pistol_Elite", FALLEN + "Shank_Pistol_Normal"
SNIPER, VANDAL = FALLEN + "Vandal_WireRifle_Elite", FALLEN + "Vandal_Rifle_Elite"
HEAVY, EXPLODER, FLYER = FALLEN + "HeavyShank_Turret_Elite", FALLEN + "Shank_Exploder_Normal", FALLEN + "Shank_Sniper_Elite"
WELDER = FALLEN + "Captain_MoltenWelder_Elite"
BOSS, GUARD = "Strike2_Fallen_Servitor_Bigmom", "Strike2_Fallen_Servitor_Order"

# The course of a strike, one step after another. A step is over
#   go       when the player has come to this area,
#   orbs     when so many orbs are in their terminals,
#   seconds  after this time,
#   boss     when he is dead,
#   or without any of them when the enemies of this step are dead, but for so many ("left"), and these groups ("until").
# What it has besides:
#   text, title  the objective and its heading, by the text ID of the client, which has them in its language
#   count        the objective has a counter: one for each of these when it is dead: names of groups, or () for all enemies
#                of this step. With orbs, the counter shows those
#   back         where the player comes back
#   music        this part of the music
#   enemies      groups of enemies that come: (name, prefab, how many, when[, edge], seconds]). seconds: so long it takes
#                them to arrive from where the level script lets them start; edge: from there they jump. Without seconds they
#                are just there.
#   events       other things that happen: (when, what, ...). what is a method of Strikes
# when: None is now, a number the seconds since the step began, a name the area the player comes to, a tuple of names: when
# these groups have come and are dead.
FIGHT, DEEPER = "TID_ReusableTerms_8Q", "TID_ReusableTerms_bW"


def slows(acceleration, slowest, fastest):
    """The properties of a BufferZoneEntity, in m/s and m/s²: air that slows down who falls."""
    return {"Speeds": [{"acceleration": acceleration, "dir": [0, 1.0, 0], "minSpeed": slowest, "maxSpeed": fastest}]}


COURSES = {300301: {"script": "JSS2", "start": "出生点 0000", "music": "music_strike2", "boss": [BOSS, GUARD],
                    # where the floor hurts, and until which step: the electric lid of the shaft, and poisoned water at its bottom
                    "hurts": [("伤害电流", 11), *((f"伤害毒水{i}", 99) for i in range(1, 8))], "steps": [
    {"text": "TID_ETS_JSS2.Strike2_L1_NOD.3YZnDakctxoRC3WKUKGpMb", "title": FIGHT, "music": "play_strike2_section_01",
     "back": "阶段复活点_00起点", "go": "任务用雷达1",
     "events": [(None, "door", "EffectDoor 0112", SHUT), (None, "door", "EffectDoor入口", OPEN), (None, "door", "EffectDoor出口", SHUT),
                (None, "make", "GuideUIMgrEntity", "指引图标控制器", {"Status_state": 2}), (None, "pads")],
     "enemies": [("守门队长", "Strike2_Fallen_Captain_Rifle_Head", 1, None), ("门口dreg1", DREG, 1, None),
                 ("门口dreg2", DREG, 1, None), ("门口dreg3", DREG, 1, None)]},
    {"text": "TID_ETS_JSS2.Strike2_L1_NOD.HqkP47YGvyEGHcfigMbmVE", "title": FIGHT, "back": "阶段复活点_01大厅前",
     "until": ("守门队长",), "left": 4,
     "enemies": [("_B0_勇士1", SNIPER, 1, "radar_b1_show", 3.8), ("_B0填充飞机L", SHANK, 4, "radar_b1_show", 3.6),
                 ("_B0填充飞机R", SHANK, 3, "radar_b1_show", 4.0)]},
    {"text": "TID_ETS_JSS2.Strike2_L1_NOD.TvEShB2ZfcvMjABisxrxgb", "title": FIGHT, "music": "play_strike2_section_02",
     "back": "阶段复活点_03走廊起始", "go": "radar_b1_5", "events": [(None, "door", "EffectDoor 0112", OPEN)],
     "enemies": [("_B1表演用飞机", SHANK, 3, "radar_b1", 6.0), ("_B1填充小怪", DREG2, 3, "radar_b1", 3.5)]},
    {"text": "TID_ETS_JSS2.Strike2_L1_NOD.uPxeY9SAhwLrZV4DNFWxXV", "title": FIGHT, "music": "play_strike2_section_03",
     "back": "阶段复活点_04装卸间", "events": [(None, "door", "EffectDoor_装卸间", SHUT)],
     "until": ("_B1上层勇士", "_B1上层锚点飞机1", "_B1上层勇士替换", "_B2楼梯1层狙击", "_B2楼梯2层狙击"), "left": 4,
     "enemies": [("_B1上层勇士", SNIPER, 1, 3, (19.6, -17.1, 5.0), 1.8), ("_B1上层锚点飞机1", HEAVY, 1, 3, (-2.2, -28.7, 12.7), 7.2),
                 ("_B1上层勇士替换", SNIPER, 1, 3, (19.7, -20.3, 4.2), 2.0),
                 ("_B2楼梯1层狙击", SNIPER, 1, 16, (19.1, -12.3, -13.3), 1.5), ("_B2楼梯2层狙击", SNIPER, 1, 16, (18.6, -12.8, -14.5), 1.5),
                 ("_B2跳跳乐飞机1", SHANK, 2, 17, (10.4, -12.1, -22.8), 4.1), ("_B2跳跳乐飞机3", SHANK, 2, 21, (-8.5, -12.2, 17.5), 5.6)]},
    {"text": "TID_ETS_JSS2.Strike2_L1_NOD.i7EQMpp8GXuBft9qUzizvc", "title": DEEPER, "music": "play_strike2_section_04",
     "go": "radar_b1_3", "events": [(None, "door", "EffectDoor_装卸间", None)],
     "enemies": [("_B1通风口末端dreg", DREG, 1, "radar_b1_2_4"), ("_B1_通风口末端dreg2", DREG, 2, "radar_b1_2_4")]},
    {"text": "TID_ETS_JSS2.Strike2_L2_NOD.trsUnsKgLRG8DKvLmxfy9S", "title": DEEPER,
     "back": "阶段复活点_05通风管结束", "go": "机房BGM雷达"},
    {"text": "TID_ETS_JSS2.Strike2_L2_NOD.utLtkZ8PXsdbiATPkFB53X", "title": FIGHT, "music": "play_strike2_section_05",
     "back": "阶段复活点_06机房前", "left": 1,
     "enemies": [("爆炸堕落者侦察机", EXPLODER, 1, None, (4.0, -34.0, 96.3), 2.1),
                 *((f"爆炸堕落者侦察机{i}", EXPLODER, 1, None, edge, 2.1) for i, edge in enumerate((
                     (13.2, -34.4, 90.9), (9.2, -34.4, 93.6), (36.1, -34.2, 151.7), (43.7, -33.3, 147.1), (38.3, -34.3, 150.5)), 1)),
                 ("_B3飞机L1", FLYER, 1, None, (31.5, -37.8, 104.5), 9.6), ("_B3飞机L2", FLYER, 1, None, (31.5, -37.8, 104.5), 9.6),
                 ("_B3飞机R1", FLYER, 1, None, (43.4, -38.1, 124.0), 7.9), ("_B3飞机R2", FLYER, 1, None, (43.4, -38.1, 124.0), 8.3),
                 ("_B3机房heavyshank", HEAVY, 1, 1, (39.4, -41.3, 99.7), 5.7),
                 ("_B3右侧杂兵", WELDER, 1, 10, (49.0, -41.5, 118.0), 4.5), ("_B3左侧杂兵", WELDER, 1, 10),
                 ("_B3勇士R1", SNIPER, 1, 10, (53.5, -41.5, 128.7), 3.3), ("_B3勇士L1", VANDAL, 1, 10, (32.2, -40.2, 93.0), 4.0),
                 ("_B3机房大魔眼", "Strike2_Fallen_PrimeServitor_Default_MiniBoss", 1, 12)]},
    {"text": "TID_ETS_JSS2.Strike2_L2_NOD.ryk8ZwUehPH8srtYMW8QWa", "title": DEEPER, "music": "play_strike2_section_06",
     "back": "阶段复活点_07机房", "go": "radar_toB3",
     "events": [(None, "door", "EffectDoor入口", OPEN), (None, "door", "EffectDoor出口", OPEN)]},
    # the room around the upper end of the shaft. The boss hangs in the middle, two terminals keep him there
    {"text": "TID_ETS_JSS2.Strike2_L3_NOD.ptfDUsdcWhrXVxtgAbmELf", "back": "阶段复活点_08c型前", "go": "boss表演雷达",
     "title": "TID_ETS_JSS2.Strike2_L3_NOD.ptfDUsdcWhrXVxtgAbmELf.Data.nodeTitle",
     "events": [(None, "boss_comes", "X7乙太魔眼_Boss", BOSS), (None, "make", "ArtModelMgrEntity", "场景对象管理器"),
                # what binds him, and the floor of the room. The real one replaces that of the scene, as it can open
                (None, "make", "InteractEntity", "以太链接标点", {"Interact_open": 0, "Status_state": DONE}),
                (None, "link", "连线特效管理对象"),
                *((None, "make", "SceneEffect", name) for name in ("连线起始特效", "连线末端特效", "电流1")),
                (None, "make", "AnimationEntity", "动画播放器1", {"charid": "s3126", "platformIdx": 1}),
                (None, "hide", "jia_building_circledevice003_c1_001"),
                (None, "turn", "JSS2_B3_Board_1", "down"), (None, "turn", "JSS2_B3_Board_2", "down"),
                (None, "terminal", "传输终端左", "左侧"), (None, "terminal", "传输终端右", "右侧")]},
    {"text": "TID_ETS_JSS2.Strike2_L3_NOD.gTEaYArvn3pZdwmKHmjHEH", "title": FIGHT, "music": "play_strike2_section_07",
     "enemies": [("翁布里克斯的侍者L", "Strike2_Fallen_Servitor_Elite_L", 1, 4),
                 ("翁布里克斯的侍者R", "Strike2_Fallen_Servitor_Elite_R", 1, 4),
                 ("_C1层狙击飞机L", FLYER, 2, 2, (-21.1, -46.0, 50.0), 4.6), ("_C1层狙击飞机R", FLYER, 2, 2, (36.4, -43.0, -24.6), 5.0),
                 ("_C1层大飞机L", HEAVY, 1, 4, (-21.1, -46.0, 50.0), 4.7), ("_C1层大飞机R", HEAVY, 1, 4, (36.4, -43.0, -24.6), 5.0),
                 ("_C2层狙击怪R", SNIPER, 1, 4)],
     "count": [("翁布里克斯的侍者L",), ("翁布里克斯的侍者R",), ("翁布里克斯的侍者L", "翁布里克斯的侍者R"), ()],
     "events": [(None, "make", "SceneEffect", "魔眼出生效果BUL"), (None, "make", "SceneEffect", "魔眼出生效果BUR"),
                (("翁布里克斯的侍者L", "翁布里克斯的侍者R"), "orb", "Strike2交互球LL", "传输终端左", "以太链接LL")]},
    {"text": "TID_ETS_JSS2.Strike2_L3_NOD.jUw9tybvfyHY6rqXPrWFVc", "orbs": 2,
     "title": "TID_ETS_JSS2.Strike2_L3_NOD.jUw9tybvfyHY6rqXPrWFVc.Data.nodeTitle",
     "enemies": [("_C回头飞机R", SHANK, 2, 6, (40.1, -52.1, -26.0), 5.1)],
     "events": [(None, "orb", "Strike2交互球RR", "传输终端右", "以太链接RR")]},
    # both terminals have an orb: the boss flees down the shaft, and the player follows
    {"text": "TID_ETS_JSS2.Strike2_L3_NOD.eoLvRDgbVSc6nKZfYwTfaZ", "music": "play_strike2_section_08", "back": "阶段复活点_09塞完球",
     "title": "TID_ETS_JSS2.Strike2_L3_NOD.eoLvRDgbVSc6nKZfYwTfaZ.Data.nodeTitle", "seconds": 7,
     # the middle floor, which can break, and air that slows down who falls
     "events": [(None, "make", "BrokenFloor", "破碎地板1"),
                (None, "hide", *(f"jia_building_circledevice003_c1_00{i}" for i in (4, 5, 6))),
                (None, "make", "BufferZoneEntity", "垂直缓冲区域3", slows(25.0, -15.0, -90.0)),
                (None, "make", "BufferZoneEntity", "垂直缓冲区域4", slows(16.0, -16.0, -100.0)),
                (1.2, "flee"), (2, "make", "SceneModelEffect", "上升气流"), (2.2, "open_lid", "动画播放器1"),
                (2.2, "make", "SceneModelEffect", "地板喷气特效")]},
    {"text": "TID_ETS_JSS2.Strike2_L3_NOD.Ss2a8CvvMFq4ALPQGgaFLQ", "go": "Radar_L4start",
     "title": "TID_ETS_JSS2.Strike2_L3_NOD.Ss2a8CvvMFq4ALPQGgaFLQ.Data.nodeTitle",
     "events": [(3, "make", "SpiningBlock", "旋转掩体", {"charid": "s4119", "platformIdx": 2, "Status_state": 2})]},
    {"text": "TID_ETS_JSS2.Strike2_L4_NOD.z9nFDGHt8NfRmhbxPPYXAV", "title": "TID_ReusableTerms_ob", "music": "play_strike2_section_09",
     "back": "阶段复活点_10boss中层", "boss": True,
     "enemies": [("_B5中层自爆2", SHANK, 1, 5, 7.2), ("_B5中层自爆3", SHANK, 1, 5, 7.5), ("_B5中层自爆2第二波", SHANK, 1, 13, 7.7),
                 ("_B5中层自爆3第二波", SHANK, 1, 13, 8.3), ("_B5中层自爆1第二波", SHANK, 1, 14, 8.1)]},
]}}


class Level:
    """A level script: what stands in a place, by name."""
    def __init__(self, script):
        self.script = script
        with open(os.path.join(enemies.LEVELS, script + ".json"), encoding="utf-8") as f:
            self.things = json.load(f)["Entities"]
        self.keys = {thing["Edit"].get("editName"): key for key, thing in self.things.items()}

    def __getitem__(self, name):
        return self.things[self.keys[name]]

    def position(self, name):
        return self.place(self[name])

    def rotation(self, name):
        return self.turn(self[name])

    def place(self, thing):
        return thing["Property"].get("position") or thing["Edit"]["localPosition"]

    def turn(self, thing):
        """Degrees around x, y and z. Directions are relative to the parent."""
        x, y, z = thing["Edit"].get("localDirection") or (0.0, 0.0, 0.0)
        parent = self.things.get(thing["Edit"].get("parent"))
        while parent:
            y += (parent["Edit"].get("localDirection") or (0.0, 0.0, 0.0))[1]
            parent = self.things.get(parent["Edit"].get("parent"))
        return x, y, z

    def start(self, name):
        """Where the enemies of a group come from: a door or a hole behind which they appear."""
        place = self[name]["Property"]
        yaw, pitch = (math.radians(place.get("capsuleModelBornAngle" + turn, 0.0)) for turn in ("Yaw", "Pitch"))
        away = place.get("capsuleModelBornDistance", 0.0)
        return [p + away * d for p, d in zip(self.position(name), (
            math.sin(yaw) * math.cos(pitch), math.sin(pitch), math.cos(yaw) * math.cos(pitch)))]


    def ids(self, name):
        """The properties of an entity by which the client knows what it is here: one thing, or one of a group of enemies."""
        key = self.keys[name]
        alone = self[name]["Type"] not in ("BatchSpawn", "MonsterBubbleBox")
        return {"belongEtsName": self.script, **({"instanceID": key, "entityKey": key} if alone else {"belongSpawnKey": key})}


@functools.lru_cache(maxsize=None)
def level(script):
    return Level(script)


def usable(number, sound, condition, **result):
    """The properties of a thing that the player can use. number: what the button says (InteractData); sound: an audio event;
    condition: (kind, number) that the client checks before it shows the button."""
    conditions = [{"interactCondType": condition[0], "conditionID": condition[1], "failTips": "", "stageConditionID": -1}] if condition else []
    return {"Interact_num": 1, "Interact_cfgs": [{
        "interactID": number, "interactAudio": sound, "num": -1, "interactCount": 0, "isLongPress": 0, "destroyOnExhaust": 0,
        "interactGraphEvent": "", "interactEffectID": "", "interactEffectScale": 1.0, "interactEffectIDDelay": 0.0,
        "interactScreenEffectID": "", "interactScreenEffectIDDelay": 0.0, "failConditionShowType": 0, "redDotName": 0, "statusData": [],
        "interactCondList": conditions,
        "interactResult": {"haveInteractResult": 1, "pickUpLiteTransformID": 0, "transformsLiteExit": [], "pickUpSkillID": "",
                           "jumpToPanelID": "", "teleportSpaceNo": 0, "teleportYaw": 0.0, "teleportPos": [], "firstClickEvent": "",
                           "addBuffIDList": [], "addBuffTime": -1.0, "dialogPlay": "", **result}}]}


ORB = {"sunshinePrefabID": "Strike2Ball", "scale": 2.0, **usable(84, 200045, (8, "104006"), pickUpLiteTransformID=int(CARRY))}
TERMINAL = {"sunshinePrefabID": "Strike2Transmission", **usable(67, 200047, (4, ""), transformsLiteExit=[int(CARRY)])}


def skills(session, form, has):
    """What the buttons do while the player carries an orb."""
    ids = [form["skillID"], *form["ReplaceSkills"]]
    for prop, entries in prologue.skills(ids).items():
        if prop in ("SkillLite_skillData", "Slot_slotData"):
            for key, value in entries.items():
                if value.get("skillID") in ids:
                    session.abilities.set(prop, key, value=value if has else None)


def arm(session, number, orb, data, loaded=False):
    """The player carries an orb (an entity) from now on: another form (SkillLiteTransformData) with a weapon of its own. Returns the slot
    of the weapon that he had in his hands, or nothing if the table is not there. loaded: it is a real weapon, with bullets."""
    player, form = session.avatar_id, combat.table("SkillLiteTransformData").get("Data", {}).get(number)
    if form is None:
        return None
    own, uid = session.slot, f"{form['tmpUseWeapon']}_{next(session.combat.numbers)}"
    session.set_props(orb, {"Interact_carryOwnerID": player.decode()})
    session.set_attr(player, ["Backpack_weaponData", uid], {"weaponID": form["tmpUseWeapon"], "ammoNum": 0}, gate.PROP_AMAP)
    session.set_attr(player, ["Equip_showWeaponItems", HAND], {"weaponID": form["tmpUseWeapon"], "dyeColor": 0}, gate.PROP_AMAP)
    session.set_attr(player, ["Equip_weaponUid", HAND], uid)
    if loaded:
        session.ammo[HAND] = [uid, form["tmpUseWeapon"], *prologue.magazine(form["tmpUseWeapon"])]
        session.show_ammo(HAND)
        session.slot = HAND
    skills(session, form, True)
    session.set_props(player, {"InteractAvatar_carryEntityID": orb.decode(), "SuperAbility_transformID": form["TransformID"],
                               "SuperAbility_tmpInstanceData": {**data, "entityID": orb.decode()}})
    session.entity_call("Weapon.ServerSetWeapon", HAND, True, eid=player)
    session.set_props(player, {"Weapon_usingSlot": HAND})
    return own


def disarm(session, number, own):
    """He has his weapon (its slot) in his hands again."""
    player, form = session.avatar_id, combat.table("SkillLiteTransformData")["Data"][number]
    if session.ammo.pop(HAND, None):
        session.slot = own
    skills(session, form, False)
    session.entity_call("Weapon.ServerSetWeapon", own, True, eid=player)
    session.set_props(player, {"Weapon_usingSlot": own, "SuperAbility_transformID": 0})
    session.entity_call("SuperAbility.ExitTransformServer", form["TransformID"], {"slot": 10}, eid=player)
    session.set_props(player, {"InteractAvatar_carryEntityID": "", "SuperAbility_tmpInstanceData": {
        "belongEtsName": "", "entityType": "", "entityKey": "", "entityID": ""}})


# Activities with a course of their own: what the session calls them
GAMES = {"prey": prey, "legacy": legacy, "bulwark": bulwark, "leviathan": leviathan, "trove": trove}


def rules(gameplay):
    """An activity: its dungeons or, for a playlist, its activities; who may play it, and how hard it is."""
    return combat.table("ActivityRuleData").get(str(gameplay), {})


def game(gameplay):
    """Its name in GAMES, if an activity has a course of its own."""
    return next((name for name, kind in GAMES.items() if kind.dungeon(gameplay)), None)


def course(gameplay):
    """The dungeon of an activity, when we know what happens there: it is written down (COURSES), or missions.py works it out."""
    if kind := game(gameplay):
        return GAMES[kind].dungeon(gameplay)
    places = [cordon.dungeon(gameplay)] if rules(gameplay).get("gameplayType") == cordon.TYPE else rules(gameplay).get("dungeonList") or []
    return next((dungeon for dungeon in places if dungeon in COURSES or dungeon in missions.dungeons(missions.TEAMS)), None)


def legends():
    """The missions of the Legendary Campaign that are open: their pages. The client knows the hard forms of these (its page ends there)."""
    return sorted(rule["entranceID"] for gameplay, rule in combat.table("ActivityRuleData").items() if on_page(gameplay) and course(gameplay))


def rotation(day):
    """What some activities stand for today, among them the raids: {activity: activity}. In which order they come is ours."""
    found = {int(gameplay): [one for one in rule["gamePlayListRotate"] if course(one)]
             for gameplay, rule in combat.table("ActivityRuleData").items() if rule.get("gamePlayListRotate")}
    return {gameplay: ones[day % len(ones)] for gameplay, ones in found.items() if ones}


def on_page(gameplay):
    """Whether it is one of the missions on the page of the Legendary Campaign. Others are forms of them for events."""
    rule = rules(gameplay)
    return rule.get("gameplayType") == LEGENDARY and gameplay.endswith("01") and rule["entranceID"] <= LAST_LEGEND


def challenges(gameplay=None):
    """The times to beat in the Legendary Campaign, or in one mission of it: {task: (seconds, reward)}."""
    found = {}
    for task, rule in combat.table("TargetListenData").items():
        condition = rule.get("condition", {})
        if rule.get("listenEvent") == "GamePlaySucceed" and condition.get("totalTime") in FAST and isinstance(condition.get("gamePlayId"), list):
            if any(on_page(str(one)) and gameplay in (None, one) for one in condition["gamePlayId"]):
                found[int(task)] = condition["totalTime"], FAST[condition["totalTime"]]
    return found


def place(gameplay):
    """The map of a strike that we have. A harder form can be another dungeon there."""
    return combat.table("DungeonData").get(str(course(gameplay)), {}).get("spaceno")


def team(me, avatar, role):
    """The fireteam of a player (me: his entity id) who is on his own. The client only takes it when he is created."""
    return {"Team_teamID": "0_" + me, "Team_teamData": {
        "leaderID": me, "teamRecruitment": {}, "leaderRequestDict": {}, "teamJoinList": [], "teamMemberDict": {me: {
            "id": me, "uid": int(avatar["roleid"]), "name": avatar.get("name", ""), "teamNo": 1, "joinTime": time.time(),
            "teamLevel": avatar.get("teamLevel", 1), "chapterLevel": 1, "roleID": role, "gameplayID": 0, "activityState": IDLE,
            "spaceno": HAVEN, "position": list(gate.SPAWN)}}}}


# The Legendary Campaign: the type of its activities (chapters 11 to 13 are in the tables, but not on the page), and what it gives. Until there
# are twelve of them in a week, more Infusion Cores are in the chest of a mission than later: the page counts them, for all its difficulties
# together. Under seven minutes and under ten minutes there is something else, once for the four missions that share it (TargetListenData)
LEGENDARY, LAST_LEGEND = 27, 15102
CORE, CORES_A_WEEK = 4500004, 12  # the item; ConstData.LEGEND_WEEKLY_LIMIT_NUM
REVIVES = 2  # so often one comes back there (DungeonNumericalData 35, wipeOutLimit). After that the mission is lost
FAST = {421: "Legend_Gold_first", 601: "Legend_Silver_first"}  # seconds: the reward (LegendMissonTaskData)
UNDONE, REWARDED = 0, -2  # UConst.LMTaskState; without a state the client takes it as done

CHEST = {"BornStatus_bornState": 2, "gameplayRewardType": "Normal", "GuideUI_visible": 1, "GuideUI_enableAvatar": 1, "GuideUI_style": -1,
         "GuideUI_offset": [0, 1.0, 0], "GuideUI_template": "PublicEventTreasure", "Status_state": CLOSED, **usable(61, 0, None)}


class Boss:
    """Umbliks-7, the big Servitor of the strike 300301. He does one thing after another (fight); the numbers of his skills are
    those of MonsterSkillData, and when he does what follows the recording."""
    SKILLS = "MS_Primeservitor_Default_"
    SLAM, BEAM, SWEEP, TELEPORT, LAST_BEAM, VOLLEY, STUNNED, DASH = "00", "01", "03", "04", "06", "07", "08", "09"
    # where he goes: a point on the ground, and how high he floats above it
    CENTRE, SMASH = ((0.5, -337.0, 0.2), 1.3), ((0.5, -334.6, -0.5), 3.4)
    MIDDLE = ((-7.2, -337.3, -4.1), 1.8), ((8.3, -337.3, -3.8), 1.8)
    LOWER = ((4.2, -468.5, -9.1), 4.0), ((12.1, -462.0, -3.2), 0.0)
    LAST, DOWN = ((3.7, -468.4, -6.6), 5.1), ((3.7, -472.4, -6.6), 3.5)
    SMASHED, RINGS = 0.7, 0.3  # with so much of his health he breaks the floor, and calls his Servitors

    def __init__(self, strikes, name, prefab_id):
        self.strikes, self.session = strikes, strikes.session
        strikes.come(name, prefab_id, 1)
        self.enemy = self.session.enemies.alive([name])[0]
        self.enemy.led = True
        strikes.protect(self.enemy, True)
        self.plan, self.until = None, 0.0  # what he is doing, and until when

    @property
    def health(self):
        return self.session.monsters.get(self.enemy.eid, 0.0) / self.session.full.get(self.enemy.eid, 1.0)

    def does(self, skill, to=None, up=0.0):
        """He uses a skill, which can take him somewhere; gives the seconds that it takes."""
        self.session.combat.strike(self.enemy, self.SKILLS + skill, time.monotonic(), to, up)
        return self.enemy.blows[self.SKILLS + skill].seconds

    def go(self, place):
        protected = self.enemy.immune
        self.strikes.protect(self.enemy, True)
        yield self.does(self.TELEPORT, *place)
        self.strikes.protect(self.enemy, protected)

    def flee(self):
        yield self.does(self.DASH, (19.4, -99.3, 12.4))
        yield from self.go(self.CENTRE)

    def fight(self):
        yield 2.0
        self.strikes.protect(self.enemy, False)
        yield 1.0
        places = itertools.cycle(self.MIDDLE)
        while self.health > self.SMASHED:
            yield from self.go(next(places))
            yield self.does(self.BEAM)
        self.strikes.protect(self.enemy, True)
        yield from self.go(self.SMASH)
        self.strikes.smash()
        yield self.does(self.SLAM) + 3.0
        self.strikes.protect(self.enemy, False)
        places = itertools.cycle(self.LOWER)
        while self.health > self.RINGS:
            yield from self.go(next(places))
            for skill in random.choice(((self.VOLLEY,), (self.SWEEP,), (self.SWEEP, self.SWEEP))):
                yield self.does(skill) + random.uniform(1, 3)
        self.strikes.protect(self.enemy, True)
        yield from self.go(self.LAST)
        guards = self.strikes.guards()
        while not self.strikes.dead(guards):
            yield 0.5
        self.strikes.protect(self.enemy, False)
        yield self.does(self.STUNNED, *self.DOWN) + 1.5
        self.strikes.last_wave()
        while True:
            yield self.does(random.choice((self.LAST_BEAM, self.SWEEP, self.VOLLEY))) + 1.0

    def tick(self, now):
        if self.plan and self.health > 0 and now >= self.until:
            self.until = now + next(self.plan, math.inf)


def objective(session, node, title, description, count, number, counts=True):
    """Show an objective, optionally with a counter, on the left of the screen."""
    session.set_attr(session.avatar_id, ["Task_taskUIControlNodes", node], {
        "nodeID": node, "result": 0, "finishList": [0], "bbValueList": [count], "hideList": [1], "showLoopTask": 0,
        "startDataJs": {
            "taskID": "defaultETSTask", "taskType": 7, "st": time.time(), "nodeTitle": title, "etsName": "",
            "timeLimit": 0.0, "showTimeLimit": 1, "groupType": 0, "groupNum": 1, "taskUIStyleID": -1, "titleRightContent": "",
            "titleRightIcon": "guide_triangletile", "showTitleRightNode": 0,
            "bbList": [{
                "nodeDesc": description, "value": number, "itemStatusType": 0,
                "itemCompleteStatusType": -1, "isOptionalTask": 0, "optionalTimeLimit": -1, "isLoopTask": 0,
                "style1_type": 3 if counts else 0, "style1_visible": 1, "style1_textureKey": "" if counts else "icon_gambit_light",
                "style2_type": 0, "style2_graduation": -1,
                "style3_type": 0, "style3_promptText": "", "beginTextureKey": "", "newNodeDesc": "", "completeNodeDesc": ""}]}},
        gate.PROP_AMAP)


def progress(session, node, count, number):
    for field, value in (("bbValueList", float(count)), ("targetValueList", number), ("finishList", 0), ("hideList", 1)):
        session.set_attr(session.avatar_id, ["Task_taskUIControlNodes", node, field], [value])


class Strikes:
    """The strike that a session's player is in, if he is in one."""
    def __init__(self, session):
        self.session = session
        self.gameplay = None  # what he plays or wants to play (ActivityRuleData)
        self.today = {}  # which of several activities some entries of the menu stand for
        self.plan, self.until, self.ready = None, 0.0, False  # the way into it, and until when it waits; what he has said
        self.voting = True
        self.leave()

    def leave(self):
        if getattr(self, "level", None):
            self.session.back = None
            if self.node:
                self.session.set_attr(self.session.avatar_id, ["Task_taskUIControlNodes", self.node], None)
            self.session.mutated.leave()
        self.course, self.level = None, None
        self.step, self.since = -1, 0.0  # since: when this step began
        self.node, self.count, self.number = None, 0, 1  # the objective on the screen, its counter and what that goes up to
        self.events = []  # what is still to happen
        self.burnt = 0.0  # when the floor hurt him last
        self.things = {}  # name -> entity id
        self.kills, self.deaths, self.started = 0, 0, 0.0
        self.counts = collections.Counter()  # damage and healing (combat.DEALT, HEALED, TAKEN)
        self.orbs, self.filled = {}, 0  # orb -> the terminal it belongs in; how many are there
        self.revives, self.over, self.done = 0, False, False  # how often he can still come back, in the Legendary Campaign; it is lost; it is won
        self.boss, self.data = None, None  # data: the entity with the state of the strike
        self.found, self.box = None, None  # what is in the chest, and its name in the level script
        self.better = False  # whether it is one of the better rewards of a week (highs.py)
        self.film = None  # the one at the start, until it is over
        self.carried, self.own = None, ""  # the orb that the player carries, and the slot of the weapon he had in his hands

    def needs(self):
        """The enemies and the level scripts of all strikes, for DRGATE_LEVELS (enemies.py)."""
        armed = {group[1] for course in COURSES.values() for step in course["steps"] for group in step.get("enemies", [])}
        return [*{*armed, *itertools.chain(*(course["boss"] for course in COURSES.values()))}], [course["script"] for course in COURSES.values()]

    # ---- the Legendary Campaign ----
    def legend(self):
        """What the player has done there: the times that he has beaten, and the Infusion Cores of this week by page."""
        state, now = self.session.avatar.setdefault("legends", {"week": 0, "cores": {}, "tasks": []}), bounties.week()
        if state["week"] != now:
            state.update(week=now, cores={})
        return state

    def props(self):
        """For the login: what today's raids are, the missions of the Legendary Campaign that are open, all of them from the beginning
        (that is ours), and what he has done there."""
        state = self.legend()
        self.today = rotation(rewards.today())
        return {"Gameplay_legendMissionList": legends(), "Gameplay_rotateGameplay": self.today,
                "Gameplay_LMTaskDict": {task: REWARDED if task in state["tasks"] else UNDONE for task in challenges()},
                "Gameplay_lmWeeklyItemLimit": {int(page): cores for page, cores in state["cores"].items()}}

    @property
    def legendary(self):
        return rules(self.gameplay).get("gameplayType") == LEGENDARY

    @property
    def game(self):
        """That of the session (GAMES), if this activity has a course of its own."""
        return getattr(self.session, game(self.gameplay) or "", None)

    @property
    def cordon(self):
        return rules(self.gameplay).get("gameplayType") == cordon.TYPE

    def cores(self):
        return self.legend()["cores"].get(str(rules(self.gameplay).get("entranceID")), 0)

    def legend_won(self, seconds):
        """The page of the mission has less to give now."""
        session, state, page = self.session, self.legend(), rules(self.gameplay)["entranceID"]
        found = sum(number for (item, _), number in rewards.roll(self.found, session.rewards.rank).items() if item == CORE)
        session.set_props(self.data, {"gameEndTime": time.time()})
        if self.cores() < CORES_A_WEEK:
            state["cores"][str(page)] = min(CORES_A_WEEK, self.cores() + found)
            session.set_attr(session.avatar_id, ["Gameplay_lmWeeklyItemLimit", page], self.cores(), gate.PROP_INT)
        beaten = {task: reward for task, (limit, reward) in challenges(self.gameplay).items() if seconds < limit and task not in state["tasks"]}
        for task in beaten:
            state["tasks"].append(task)
            session.set_attr(session.avatar_id, ["Gameplay_LMTaskDict", task], REWARDED, gate.PROP_INT)
        session.rewards.give(*beaten.values())

    # ---- the way into a strike and back ----
    def state(self, gameplay, state, **match):
        """What the player is doing, for the client. match: more about the search for a fireteam."""
        player = self.session.avatar_id
        self.session.set_props(player, {"Gameplay_gameplayID": gameplay, **{"Match_" + name: value for name, value in match.items()}})
        self.session.set_props(player, {"Gameplay_activityState": state})
        for name, value in (("gameplayID", gameplay), ("activityState", state)):
            self.session.set_attr(player, ["Team_teamData", "teamMemberDict", player.decode(), name], value)

    def match(self, gameplay, voting=True, again=False):
        """The player wants to play a strike, or any one of a playlist, or to race. 0: he does not want to any more. voting: with others who
        look for a fireteam too. In Operation Cordon they vote for the modifiers then. again: he goes on in a tower of the Realm of the Nine."""
        self.voting = voting
        if self.session.race.known(gameplay):
            self.plan, self.until = self.session.race.search(gameplay), 0.0
            return
        if self.session.nine.known(gameplay):
            self.plan, self.until = self.climb(gameplay, again), 0.0
            return
        gameplay = self.today.get(gameplay, gameplay)
        self.plan, found = None, [g for g in rules(gameplay).get("gamePlayList") or [gameplay] if self.known(g)]
        if found:
            self.plan, self.until = self.search(gameplay, random.choice(found)), 0.0
        else:
            self.state(0, IDLE, **SEARCH)
            if gameplay:
                self.session.entity_call("Gameplay.ServerStartGameplayFail", gameplay, NOT_OPEN, {}, eid=self.session.avatar_id)

    def known(self, gameplay):
        """Whether an activity can be played: we know the course of its dungeon, and have the level script."""
        dungeon = course(gameplay)
        try:
            if game(gameplay):
                return True
            return bool(dungeon and (level(COURSES[dungeon]["script"]) if dungeon in COURSES else missions.plan(dungeon)))
        except OSError:
            self.session.log(f"strike {dungeon}: its level script is missing in runtime/levels (tools/gamedata.py makes it)")

    def search(self, gameplay, strike):
        """What the live server did until the player was in the strike. It looked for others, and after 14 seconds it took bots.
        Here is nobody to wait for."""
        player, avatar = self.session.avatar_id, self.session.avatar
        me = player.decode()
        self.ready = False
        self.state(gameplay, MATCHING, confirmTime=time.time(), matchCount=1)
        yield 3.0
        self.session.entity_call("Match.MatchSuccess", eid=player)
        self.state(strike, FOUND, confirmTime=0.0, matchCount=0)
        yield 1.0
        self.session.set_map(player, "Match_avatarState", {me: 0})
        self.session.set_map(player, "Match_confirmDict", {me: {
            "uid": int(avatar["roleid"]), "name": avatar.get("name", ""), "teamLevel": avatar.get("teamLevel", 1), "camp": 2, "confirmState": 0,
            "chapterLevel": 1, "season_level": 1, "plaqueID": 0, "curTitle": 0, "curRankTitle": {}, "guildBrief": "", "psRank": 0, "troveRank": 0,
            **(self.session.cordon.wishes() if rules(strike).get("gameplayType") == cordon.TYPE else {})}})
        self.state(strike, CONFIRMING, confirmTime=time.time(), isMatchStart=int(self.voting))
        start = time.monotonic()
        while not self.ready and time.monotonic() < start + CONFIRM:
            yield 0.2
        self.session.set_attr(player, ["Match_avatarState", me], 1)
        yield 1.0
        yield from self.start(strike)

    def start(self, strike):
        self.state(strike, STARTING, confirmTime=-1.0)
        yield 1.0
        self.enter(strike)
        self.state(strike, PLAYING, **SEARCH)

    def climb(self, gameplay, again):
        """Into a tower of the Realm of the Nine (nine.py). There he is alone."""
        self.state(gameplay, STARTING, confirmTime=-1.0)
        yield 1.0
        self.gameplay = gameplay
        self.session.nine.begin(gameplay, again)
        self.state(gameplay, PLAYING, **SEARCH)

    def again(self):
        """The player starts his strike once more, after its end or in the middle of it."""
        if self.session.nine.known(self.gameplay):
            self.match(self.gameplay)
        elif self.gameplay:
            race = self.session.race
            self.plan, self.until = (race.search if race.known(self.gameplay) else self.start)(self.gameplay), 0.0

    def enter(self, gameplay):
        """The player starts a strike."""
        dungeon = course(gameplay)
        self.session.combat.wake()
        place = None  # that of the mission (prologue.begin)
        if dungeon in COURSES:
            stage, start = level(COURSES[dungeon]["script"]), COURSES[dungeon]["start"]
            place = stage.position(start), math.radians(stage.rotation(start)[1])
        elif kind := game(gameplay):
            place = GAMES[kind].start(dungeon)
        self.gameplay, avatar, me = gameplay, self.session.avatar, self.session.avatar_id.decode()
        self.session.set_props(self.session.avatar_id, {"Dungeon_dgNo": dungeon})
        self.session.enter_dungeon(
            dungeon, place, gameplayID=gameplay, isMatchEnter=True,
            exitSpaceNo=HAVEN, matchData={"gameplayID": gameplay, "avatarData": {me: {
                "id": me, "uid": int(avatar["roleid"]), "name": avatar.get("name", ""), "roleID": self.session.characters.role, "camp": 2,
                "teamNo": 1, "team_level": avatar.get("teamLevel", 1), "chapter_level": 1, "plaqueID": 0, "curTitle": 0, "curRankTitle": {},
                "guildBrief": "", **(self.session.trove.loading() if game(gameplay) == "trove" else {})}}})

    def exit(self):
        """The player goes back to Haven."""
        legendary, self.gameplay = self.legendary, None
        self.state(0, IDLE)
        self.session.combat.wake()
        self.session.entity_call("Dungeon.LeaveDungeon", self.session.dungeon, eid=self.session.avatar_id)
        self.session.set_props(self.session.avatar_id, {"Dungeon_dgNo": 0})
        self.session.rewards.left()
        self.session.enter_space(HAVEN, gate.SPAWN, 0.0, out=legendary)

    @property
    def scene(self):
        """CombatSceneData: how hard this strike is."""
        return rules(self.gameplay).get("combatSceneId") if self.level else None

    def reward(self):
        """What is in the chest (RewardDetail): something special at the first time, and something better a few times a week."""
        ways = combat.table("GameplayRewardData").get(str(self.gameplay), {}).get("Normal", {})
        if self.legendary and "weekly" in ways and self.cores() < CORES_A_WEEK:
            return ways["weekly"]["rewardID"]
        way, self.better = self.session.highs.way(self.gameplay)
        return way.get("rewardID", "Strike_Normal")

    def hand_out(self, box=None):
        self.session.rewards.won(self.gameplay, self.found, box, self.game.extra() if self.game is self.session.trove else ())
        if self.better:
            self.better = False
            self.session.highs.take(self.gameplay)

    def arrive(self):
        """The player stands in a new place."""
        for name, value in (("spaceno", self.session.spaceno), ("spaceid", self.session.space_id)):
            self.session.set_attr(self.session.avatar_id, ["Team_teamData", "teamMemberDict", self.session.avatar_id.decode(), name], value)
        if not self.gameplay or course(self.gameplay) != self.session.dungeon:
            return
        self.course, now = COURSES.get(self.session.dungeon), time.time()
        self.level = level(self.course["script"] if self.course else missions.names(self.session.dungeon)[0])
        self.revives = REVIVES
        kind = ("DungeonLegendaryCampaignDataEntity" if self.legendary else GAMES[game(self.gameplay)].ENTITY if self.game else
                "DungeonStrikeDataEntity")
        self.data = self.session.create_in_space(kind, {
            "createTime": now, "gameplayID": self.gameplay, "dungeonNo": self.session.dungeon, "gameTime": -1.0,
            "spaceid": self.session.space_id, "modelVisibleDict": {0: {}}, "avatarInfo": {self.session.avatar_id.decode(): self.player()},
            **({"initReviveTime": REVIVES, "reviveTime": REVIVES} if self.legendary else {}),
            **(self.session.cordon.run() if self.cordon else {}), **(self.game.run() if self.game else {})}, self.session.position)
        self.session.set_props(self.data, {"startTime": now, "endTime": now + 1e6, "playerAvatarCnt": 1, "isDungeonStart": 1})
        self.started = now
        self.since = time.monotonic()
        film = combat.table("DungeonData").get(str(self.session.dungeon), {}).get("startMovieData", {})
        shown = rules(self.gameplay).get("difficulty") in film.get("difficulty", [])
        if shown:
            # The client plays it when the loading screen closes. It is named as a whole: a field would start it at once
            self.session.set_props(self.session.avatar_id, {"Movie_curMovie": {"movieType": 0, "movieID": film["id"]}})
        self.film = film["id"] if shown else None
        self.later(FILM if shown else 1.5, "begin")
        self.session.entity_call("Match.MatchLoaded", eid=self.session.avatar_id)  # the loading screen closes

    def film_over(self, film):
        """The film at the start has ended, or the player has skipped it."""
        if self.film is not None and film == self.film:  # a client that names no film does not start a strike that shows none
            self.begin()

    def begin(self):
        """The strike begins. After OnTeleportOut the client shows the player only when he comes a second time."""
        self.film = None
        self.session.mutated.begin()
        if self.legendary:  # the clock on the screen starts
            self.started = time.time()
            self.session.set_props(self.data, {"gameStartTime": self.started})
        if self.cordon:
            self.started = time.time()
            self.session.cordon.begin()
        if self.game:
            self.session.teleport(*GAMES[game(self.gameplay)].start(self.session.dungeon))
            self.game.begin(self.data)
        elif self.course:
            start = self.course["start"]
            self.session.teleport(self.level.position(start), math.radians(self.level.rotation(start)[1]))
            self.next()
        else:  # it runs as a mission does (prologue.Prologue), but for its end
            self.session.teleport(*missions.begin(self.session.dungeon))

    def next(self):
        """On to the next step."""
        self.tell_done()
        self.step, self.since = self.step + 1, time.monotonic()
        if self.step == len(self.course["steps"]):
            self.won()
            return
        step = self.course["steps"][self.step]
        self.session.log(f"strike: step {self.step} {step['text']}")
        self.events = step.get("events", []) + [(when, "come", name, *group, *way) for name, *group, when, way in (
            (*wave[:4], wave[4:]) for wave in step.get("enemies", []))]
        self.tell(step)
        if "back" in step:
            self.comes_back(step["back"])
        if step.get("boss"):
            self.boss.plan, self.boss.until = self.boss.fight(), 0.0
        if "music" in step:
            self.play(self.course["music"], step["music"])

    def player(self, **more):
        """What the client shows of a player in the state of the strike and in its result."""
        avatar = self.session.avatar
        return {"uid": int(avatar["roleid"]), "name": avatar.get("name", ""), "roleID": self.session.characters.role,
                "camp": trove.CAMP if self.game is self.session.trove else 2, "guildId": "", "guildBriefName": "",
                "score": float(self.kills), "killNum": self.kills, "deadNum": self.deaths,
                "assistNum": 0, "plaqueID": 0, "talentNum": 1, "roleDressID": 0, "stickersData": {}, "skinColor": {},
                "reliquaryDressID": 0, **more}

    def dealt(self, enemy, damage):
        """The player has hurt an enemy."""
        self.counts[combat.by_rank(combat.table("BasePrefab/MonsterPrefab").get(enemy.prefab_id, {}), combat.DEALT)] += damage

    def won(self):
        """The boss is dead: the others give up, the result is on the screen, and there is a chest."""
        if self.over or self.done:
            return
        self.session.mutated.won()
        session, player = self.session, self.session.avatar_id
        session.log("strike: won")
        seconds = time.time() - self.started
        if self.cordon and not self.session.cordon.won():
            self.lost()
            return
        self.done = True
        self.found, result = self.reward(), self.result(seconds)
        for enemy in session.enemies.alive():
            session.damage(enemy.eid, {}, session.monsters[enemy.eid])
        if self.course:
            self.play(self.course["music"], "play_strike2_section_12")
        session.set_props(self.data, {"isFinish": 1})
        if self.legendary:
            self.legend_won(seconds)
        self.treasure()
        session.entity_call("Dungeon.Succeed", result, eid=player)
        session.bounties.won(rules(self.gameplay))
        session.handbook.receive(self.found)
        facts = session.cordon.facts if self.cordon else {"troveRanking": 1} if self.game is session.trove else {}
        session.season.won(self.gameplay, seconds, selfDeadNum=self.deaths, allDeadNum=self.deaths, mvp=1, **facts)  # he is alone in his team
        session.quests.won_strike(self.gameplay)
        self.ended()
        self.course, self.events = None, []

    def lost(self):
        """He has died once too often in the Legendary Campaign, or his score in Operation Cordon is too low. The result has the way out,
        and CHALLENGE AGAIN."""
        session = self.session
        session.log("strike: lost")
        session.set_props(self.data, {**({"gameEndTime": time.time()} if self.legendary else {}), "isFinish": 1})
        session.entity_call("Dungeon.Failed", self.result(time.time() - self.started, False), eid=session.avatar_id)
        self.ended()
        self.over = True

    def ended(self):
        """So that he can play it again from there. The client still looks up the stage of Operation Cordon by its activity."""
        self.state(self.gameplay if self.cordon else 0, IDLE)

    def result(self, seconds, won=True):
        """What the screen after a strike shows: the numbers of the player, and the best that he has ever had here."""
        session, avatar, gameplay = self.session, self.session.avatar, str(self.gameplay)
        done, best = avatar.setdefault("finished", {}), avatar.setdefault("records", {}).setdefault(gameplay, {})
        if won:
            done[gameplay] = done.get(gameplay, 0) + 1
            session.set_attr(session.avatar_id, ["Gameplay_finishGameplays", self.gameplay], done[gameplay], gate.PROP_INT)
        counts = {kind: float(n) for kind, n in self.counts.items()}
        sums = {kind: sum(n for part, n in counts.items() if part // 1000 == kind) for kind in (1, 2, 3)}  # damage, healing, damage taken
        best.update({str(kind): max(n, best.get(str(kind), 0.0)) for kind, n in sums.items()})
        if won:
            best["totalTime"] = min(seconds, best.get("totalTime", math.inf))
        gate.DB.save()
        equips = session.characters.equips[session.characters.role].values()
        player = self.player(isRobot=False, weapons={uid: session.weapons[uid] for uid in equips if uid in session.weapons}, bondData={},
                             roleSettleEmoteSlots={}, curRankTitle={}, showDynamic=0, haloEffectLevel=0, signFlag=0, rolePrimeLevel=0,
                             roleAwokeFlag=0, entryTypeDict=sums)
        wait = 5.0 if self.game and not self.game.box else LEAVE - 120.0  # until the page with the result comes by itself: time for the chest
        return {"isSucceed": won, "mvp": session.avatar_id.decode(), "gameplayID": self.gameplay, "logicEndTime": time.time(),
                "totalTime": seconds, "leaveTime": LEAVE, "delayResultUI": wait, "hightRewrad": self.better, "taskFlag": False,
                "recordResultData": {int(kind) if kind.isdigit() else kind: n for kind, n in best.items()},
                "avatarInfo": {session.avatar_id.decode(): {**counts, **player}}, **(self.game.more() if self.game is session.trove else {})}

    def treasure(self):
        """The chest is where the level script has one, or beside the player if that is somewhere else. Without one he gets what would be
        in it at once."""
        session, player = self.session, self.session.avatar_id
        boxes = [name for name in self.level.keys if self.level[name]["Type"] == missions.CHEST and (not self.game or name == self.game.box)]
        self.box = min(boxes, key=lambda name: math.dist(self.level.position(name), session.position), default=None)
        if self.box is None:
            self.hand_out()
            return
        x, y, z = session.position
        beside = None if math.dist(self.level.position(self.box), session.position) < FAR else (
            x + 3 * math.sin(session.yaw), y, z + 3 * math.cos(session.yaw))
        self.create(missions.CHEST, self.box, beside, **CHEST, GuideUI_avatars=[player.decode()])
        session.set_attr(player, ["Dungeon_canPickReward", self.chest], [self.things[self.box].decode()])

    @property
    def chest(self):
        return f"{self.level.script}_{self.level.keys[self.box]}"

    def play(self, bank, event):
        self.session.entity_call("Audio.PlayAudioByBank", bank, event, [], False, self.session.spaceno, eid=self.session.avatar_id)

    # ---- the objective ----
    def tell(self, step):
        """What to do now, on the left of the screen. The client looks up the text."""
        self.node, counts = step["text"].rsplit(".", 1)[1], "orbs" in step or "count" in step
        self.count, self.number = self.counted(step), step.get("orbs") or len(step.get("count", "."))
        objective(self.session, self.node, f"ZH_STR(, {step['title']})", f"ZH_STR(, {step['text']}.Data.bbList.0.nodeDesc)",
                  self.count, self.number, counts)

    def counted(self, step):
        return self.filled if "orbs" in step else sum(self.dead(names) for names in step.get("count", ()))

    def tell_more(self, step):
        """The counter of the objective."""
        if (count := self.counted(step)) != self.count:
            self.count = count
            progress(self.session, self.node, count, self.number)

    def tell_done(self):
        if self.node:
            path = ["Task_taskUIControlNodes", self.node]
            for field, value in (("bbValueList", [float(self.number)]), ("finishList", [1]), ("result", 1)):
                self.session.set_attr(self.session.avatar_id, [*path, field], value)
            self.session.set_attr(self.session.avatar_id, path, None)
            self.node = None

    # ---- what stands there ----
    def create(self, cls, name, place=None, **props):
        """A thing of the level script. The client knows the rest of it. place: if it is not where the script has it."""
        self.things[name] = self.session.create_in_space(cls, {
            **self.level.ids(name), "rotation": list(self.level.rotation(name)), "scale": self.level[name]["Edit"].get("localScale", 1.0),
            **props}, place or self.level.position(name))

    def door(self, name, state):
        if state is None:
            self.session.remove_entity(self.things.pop(name))
        elif name in self.things:
            self.session.set_props(self.things[name], {"Status_state": state})
        else:
            self.create("EffectDoor", name, Status_state=state)

    def make(self, cls, name, props={}):
        self.create(cls, name, **props)

    def pads(self):
        """In the shaft: they throw a player who falls along the wall towards the middle."""
        for name, thing in ((name, self.level[name]) for name in self.level.keys if name and self.level[name]["Type"] == "LauncherPad"):
            self.create("LauncherPad", name, Status_state=2, charid=thing["Property"]["charid"], destPosition=thing["Property"]["destPosition"])

    def link(self, name):
        """A ray between two things. Which ones is in the level script."""
        self.create("LinkEffectMgrEntity", name, takeEffectID=-1)

    def hide(self, *models):
        """The client does not show these models of the scene any more. 0: the level (aoiLevels of the player) they are in."""
        for model in models:
            self.session.set_attr(self.data, ["modelVisibleDict", 0, model], {"modelName": model, "defaultVisible": 0}, gate.PROP_AMAP)
        self.session.entity_call("OnModelVisibleChange", eid=self.data)

    def turn(self, model, state):
        """A model of the scene that can move goes to another state."""
        self.session.set_attr(self.data, ["modelState", model], {"changeTime": time.time(), "modelName": model, "state": state, "entityId": ""},
                              gate.PROP_AMAP)
        self.session.entity_call("UpdateModelState", model, state, [], "", eid=self.data)

    # ---- the boss ----
    def boss_comes(self, name, prefab_id):
        self.boss = Boss(self, name, prefab_id)

    def flee(self):
        """The boss breaks loose, the glass in front of him is gone, and the light is another one."""
        self.gone("连线特效管理对象", "连线起始特效", "连线末端特效")
        self.session.set_props(self.things["场景对象管理器"], {"takeEffectID": -1})
        self.boss.plan, self.boss.until = self.boss.flee(), 0.0

    def open_lid(self, name):
        """The way down the shaft."""
        for field, value in (("beginTime", time.time()), ("action", "AnimationOpen")):
            self.session.set_props(self.things[name], {field: value})

    def later(self, seconds, what, *args):
        self.events.append((time.monotonic() - self.since + seconds, what, *args))

    def smash(self):
        """The boss breaks the middle floor. It shakes first."""
        self.play(self.course["music"], "play_strike2_section_10")
        self.later(2.2, "make", "SceneModelEffect", "地板开始震动特效")
        self.later(2.2, "status", 4, "破碎地板1", "旋转掩体")
        self.later(2.4, "make", "SceneModelEffect", "地板持续震动特效")
        self.later(4.0, "status", 3, "破碎地板1")
        self.later(6.0, "status", 3, "旋转掩体")
        self.later(8.8, "make", "SceneModelEffect", "地板碎裂特效")
        self.later(10.0, "gone", "破碎地板1", "旋转掩体", "地板开始震动特效", "地板持续震动特效")
        self.later(10.0, "comes_back", "阶段复活点_11boss下层")
        for name, prefab_id, edge, seconds in (
                ("_B5常规远程_1", SHANK, (-45.9, -455.8, 8.8), 10.3), ("_B5常规远程_4", SHANK, (-45.9, -455.8, 9.1), 10.3),
                ("_B5狙击飞机1", FLYER, (-4.1, -455.0, 8.1), 17.2), ("_B5狙击飞机2", FLYER, (8.9, -455.0, 12.5), 19.7),
                ("_B5狙击飞机3", FLYER, (-13.1, -455.0, -13.4), 16.8)):
            self.later(18.0, "come", name, prefab_id, 1, edge, seconds)

    def guards(self):
        """Six Servitors around the boss. The outer three protect the inner three, each its own one, and those protect him.
        Returns the inner ones."""
        self.play(self.course["music"], "play_strike2_section_11")
        for i in (1, 2, 3):
            inner, outer = f"内圈连线魔眼{i}", f"外圈连线魔眼{i}"
            for start, who in ((1.0, inner), (4.0, outer)):
                self.later(start, "make", "SceneEffect", f"{who[0]}魔眼出生效果下{i}")
                self.later(start + 3.0, "come", who, GUARD, 1)
            self.later(4.0, "guarded", inner)
            self.later(4.0, "link", f"内圈连线特效管理器 - 普通{i}")
            self.later(7.0, "link", f"外圈连线特效管理器 - 虚空{i}")
            self.events += [((outer,), "unguarded", i), ((inner,), "gone", f"内圈连线特效管理器 - 虚空{i}")]
        return tuple(f"内圈连线魔眼{i}" for i in (1, 2, 3))

    def guarded(self, name):
        for enemy in self.session.enemies.alive([name]):
            self.protect(enemy, True)

    def unguarded(self, i):
        """An outer Servitor is dead: the inner one is not protected any more, and its ray to the boss has another colour."""
        for enemy in self.session.enemies.alive([f"内圈连线魔眼{i}"]):
            self.protect(enemy, False)
        self.gone(f"外圈连线特效管理器 - 虚空{i}", f"内圈连线特效管理器 - 普通{i}")
        self.link(f"内圈连线特效管理器 - 虚空{i}")

    def last_wave(self):
        for i, edge, seconds in ((1, (-4.1, -466.8, 8.1), 8.1), (2, (18.3, -466.8, 2.4), 8.3), (3, (10.8, -466.8, -19.9), 8.5),
                                 (4, (-9.5, -466.8, -11.3), 8.0)):
            self.later(1.0, "come", f"_B5常规第二波远程_{i}", SHANK, 1, edge, seconds)

    def status(self, state, *names):
        for name in names:
            self.session.set_props(self.things[name], {"Status_state": state})

    def gone(self, *names):
        for name in names:
            self.session.remove_entity(self.things.pop(name))

    def comes_back(self, name):
        """Where the player comes back from now on."""
        self.session.back = self.level.position(name), math.radians(self.level.rotation(name)[1])

    # ---- orbs ----
    def terminal(self, name, side):
        self.create("InteractSubmitorEntity", name, **TERMINAL)
        self.create("SceneEffect", side + "以太流动效果")

    def orb(self, name, terminal, glow):
        """An orb appears, and the terminal it belongs in opens. glow: around the orb."""
        self.orbs[name] = terminal, glow, terminal[-1] + "侧"  # the names of the effects at a terminal begin with its side
        self.create("InteractWeaponEntity", name, **ORB)
        for effect in (glow, self.orbs[name][2] + "塞球机以太效果"):
            self.create("SceneEffect", effect)
        self.session.set_props(self.things[terminal], {"Status_state": READY, "Interact_open": 1})

    def use(self, eid):
        """The player has used something. Says whether it was a thing of the strike."""
        name = next((name for name, thing in self.things.items() if thing == eid), None)
        if name in self.orbs and not self.carried:
            self.pick_up(name)
        elif self.carried and name == self.orbs[self.carried][0]:
            self.hand_in()
        elif name and name == self.box:
            self.session.set_props(eid, {"Status_state": OPENED, "GuideUI_visible": 0})
            self.session.set_attr(self.session.avatar_id, ["Dungeon_canPickReward", self.chest], None)
            self.hand_out(eid)
            self.things.pop(name)
        return name is not None

    def pick_up(self, name):
        orb = self.things[name]
        self.own = arm(self.session, CARRY, orb, {"belongEtsName": self.level.script, "entityType": "InteractWeaponEntity",
                                                  "entityKey": self.level.keys[name]})
        if self.own:
            self.carried = name
            self.gone(self.orbs[name][1])
            self.session.set_props(orb, {"visible": False})

    def drop(self):
        """The player has died: an orb is back at its place. A fall does not cost a revive: we do not know all platforms."""
        self.deaths += 1
        if self.legendary and self.data and not self.over and not self.done and self.session.combat.killer:
            if self.revives:
                self.revives -= 1
                self.session.set_props(self.data, {"reviveTime": self.revives})
            else:
                self.lost()
        if self.carried:
            orb, glow = self.things[self.carried], self.orbs[self.carried][1]
            self.empty_hands()
            self.create("SceneEffect", glow)
            self.session.set_props(orb, {"visible": True, "Interact_carryOwnerID": ""})

    def empty_hands(self):
        """The player does not carry the orb any more."""
        disarm(self.session, CARRY, self.own)
        self.carried = None

    def hand_in(self):
        """The orb is in its terminal."""
        orb = self.carried
        terminal, _, side = self.orbs.pop(orb)
        self.empty_hands()
        self.gone(orb, side + "塞球机以太效果", side + "以太流动效果")
        self.create("SceneEffect", side + "塞球效果")
        self.session.set_props(self.things[terminal], {"Status_state": DONE, "Interact_open": 0})
        self.filled += 1

    def come(self, name, prefab_id, number, *way):
        """A group of enemies arrives."""
        *edge, seconds = way or (0.0,)
        arrival = None
        if seconds:
            alone = self.level[name]["Type"] == "Monster"  # the level script does not say where it comes from
            arrival = {enemies.BORN_TYPE: JUMPS if edge else WALKS, enemies.BORN_FROM: list(edge[0]) if alone else self.level.start(name)}, seconds
            if edge:
                arrival[0][enemies.BORN_EDGE] = list(edge[0])
        self.session.enemies.come(name, [prefab_id] * number, self.level.position(name),
                                  math.radians(self.level.rotation(name)[1]), arrival, self.level.ids(name))

    def protect(self, enemy, on):
        """Whether nothing hurts an enemy."""
        enemy.immune = on
        self.session.set_props(enemy.eid, {"protectedParts": dict.fromkeys(("all", "body", *combat.weak_spots(enemy.prefab_id)), int(on))})

    def dead(self, names, left=0):
        """Whether these groups of enemies have come and are dead, but for so many. Without names, all of this step."""
        names = names or [group[0] for group in self.course["steps"][self.step].get("enemies", [])]
        return len(self.session.enemies.alive(names)) <= left and not any(
            what == "come" and args[0] in names for _, what, *args in self.events)

    def near(self, area):
        (x, y, z), (px, py, pz), (wide, high) = self.level.position(area), self.session.position, WIDE.get(area, (RANGE, HEIGHT))
        return math.hypot(px - x, pz - z) < wide and abs(py - y) < high

    def happens(self, when, now):
        if when is None or isinstance(when, (int, float)):
            return now >= self.since + (when or 0)
        if isinstance(when, str):
            return self.near(when)
        return self.dead(when)

    def tick(self, now):
        """Ten times a second."""
        if self.plan and now >= self.until:
            self.until = now + next(self.plan, math.inf)
        if not self.level or not self.session.arrived or self.session.position is None:
            return
        if self.cordon:
            self.session.cordon.tick(now)
        if self.boss:
            self.boss.tick(now)
        for event in self.events[:]:
            when, what, *args = event
            if self.happens(when, now):
                self.events.remove(event)
                getattr(self, what)(*args)
        if self.step < 0 or not self.course:
            return
        if now > self.burnt + 0.5 and any(self.step < until and self.near(area) for area, until in self.course.get("hurts", ())):
            self.burnt = now
            self.session.combat.wound(None, HURT, None)
        step = self.course["steps"][self.step]
        self.tell_more(step)
        if (self.near(step["go"]) if "go" in step else self.filled >= step["orbs"] if "orbs" in step else
                now > self.since + step["seconds"] if "seconds" in step else self.boss.health <= 0 if "boss" in step else
                self.dead((), step.get("left", 0)) and ("until" not in step or self.dead(step["until"]))):
            self.next()


class Handlers:
    """The client's calls about activities, for GateSession."""
    def cs_Gameplay__GetMatchHealth(self, eid, gameplay, *rest):
        """The player has chosen an activity: how many others want to play it?"""
        self.entity_call("Gameplay.GetMatchHealthCB", gameplay, ENOUGH, eid=self.avatar_id)

    def cs_Gameplay__SetGamePlay(self, eid, gameplay, *rest):
        self.strikes.match(gameplay)

    cs_Gameplay__SetGamePlayWithRecruitment = cs_Gameplay__SetGamePlay

    def cs_Match__CancelMatch(self, eid, *rest):
        self.strikes.match(0)

    def cs_Match__ConfirmOperate(self, eid, ready, *rest):
        """READY or REJECT. The client shows who has said no, and closes the window after three seconds."""
        if ready and rest:
            self.cordon.preset(rest[0])
        self.strikes.ready = ready
        self.set_attr(self.avatar_id, ["Match_avatarState", self.avatar_id.decode()], 1 if ready else 2)
        if not ready:
            self.strikes.match(0)

    def cs_Match__SyncMatchLoadingProgress(self, eid, percent, *rest):
        """The loading screen shows how far everybody is."""
        self.race.loaded = percent
        self.entity_call("Match.SyncMatchLoadingProgress", {
            self.avatar_id.decode(): percent, **{eid.decode(): 100 for eid in self.race.racers if eid != self.avatar_id}}, eid=self.avatar_id)

    def cs_Dungeon__OnPlayerExitDungeon(self, eid, *rest):
        self.go_out() if self.mission and not self.strikes.gameplay else self.strikes.exit()

    def cs_Gameplay__TryPlayAgain(self, eid, *rest):
        """CHALLENGE AGAIN on the result. The live server asked the others of the fireteam first."""
        self.strikes.again()

    def cs_Gameplay__TryExitDungeon(self, eid, again, *rest):
        """The door on the right of the screen: CHALLENGE AGAIN or CONFIRM."""
        if self.mission and not self.strikes.gameplay:
            self.enter_dungeon(self.mission) if again else self.go_out()
        else:
            self.strikes.again() if again else self.strikes.exit()
