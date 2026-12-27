"""The first mission of a new player (dungeon 602201, docs/prologue.md): cutscenes, objectives and enemies.

The client only shows them: which cutscene comes next, what the objective is, where the enemies are, how much a
bullet hurts and when they are dead is the server's business. STORY is the script, one step after another; Prologue is
the part of GateSession that runs it. The places of the enemies are ours (the client does not have them): points
on the way that a player has walked over.
"""
import asyncio
import base64
import collections
import functools
import json
import math
import os
import random
import time

import abilities
import combat
import courses
import enemies
import gate  # the module that imports this one: used only when a session runs
import militia
import missions
import nine
import rewards
import shields
import sights
import strikes
import unsheathed
import walker
import zev
from missions import some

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
LOST = 90.0  # seconds of walking without getting any closer: then there is no way (search_way)
PAUSE = 1.5  # seconds between the last enemy of a fight and the next step
VOICE, LONGEST = "camp_Prologue_M1_", 30.0  # DialogData: the lines of this mission; seconds after which one is over in any case
DYING, BACK = ("95", "96"), ("104", "105", "106")  # what Zev says when the player dies, and when he is on his feet again
FALLS, FIRM = 3, 1.0  # so often he falls in the same step: then he does not get there; seconds on the ground until it counts (comeback)
PAD_WORKS, GATE_OPEN = 2, 6 << 40  # Status_state (UConst.SceneEntityStatus)
SHUTTER_DOWN, SHUTTER_UP = 16, 32  # the same of a Door: UNINTERACTABLE, UNINTERACTABLE_OPEN
# What the client hears from the server about a launch pad (ParabolaLauncherPadProperty)
PAD_KNOWS = ("charid", "launcherUseTime", "calibrationRBRadius", "startPosUseOffset", "startPosOffset", "startPos", "endPos", "arch", "initSpeed",
             "accSpeed", "archRot", "applyRot", "turnDist", "targetYaw", "adsorbSpeed", "adsorbAccSpeed", "startAudioID", "inertiaDuration",
             "startScreenEffect", "midScreenEffect", "endScreenEffect", "lockCamera", "cameraLockPos", "disableCCT", "enablePreloadPivots")
# What the client explains on the screen (GuideInfo). The first one stops the game while it is read, and leads to a hint
JUMP_UP = 204
LOOK, MOVE, JUMP, FIRE, RELOAD, MELEE, ABILITY = 152, 153, 154, 155, 162, 163, 164  # hints: which key to press
READ = 233  # the same: the button with the words of the mission
POWER_WEAPONS = 60011  # GuideScreenHalfUI: a small window at the side that does not stop the game, and goes away by itself
POWER_AMMO, LEGS, CORE = 50001, 50002, 50017  # GuideTipMessage: a box at a place in the world, for some seconds
TIP_POS = 1  # the kind of tip that stays at a place
HINT, READING = 20.0, 60.0  # seconds: so long a hint stays (svrTimeOut), and at most nothing hurts him while he reads (ours)
HOLE, BESIDE = 60.0, 15.0  # metres around a place without ground where he cannot get; so far in front of him enemies stand that wait there
SWORD_DAMAGE, SWORD_REACH, SWORD_WIDTH = 276.0, 20.0, 2.5
FIST_DAMAGE, FIST_REACH = 60.0, 4.0

DREG, WRETCH, SHANK, VANDAL, ELITE, WALKER = (
    "Common_Fallen_Dreg_Pistol_Normal", "M1_Fallen_Wretch_Spear_Normal", "Common_Fallen_Shank_Pistol_Normal",
    "Common_Fallen_Vandal_Rifle_Normal", "Common_Fallen_Vandal_Rifle_Elite", "M1_Fallen_Walker_Multi_Parent_Base")
RIFLE, LAUNCHER = "aw01c01", "aw13c01"  # WeaponData: what the player finds on the way
SWORD = "relic308"  # the same: the sword; it is in the hands only while an ability needs it
BULLETS = {RIFLE: (37, 370), LAUNCHER: (6, 21)}  # in the magazine, in reserve
BRICK = 2, 10  # grenades in a brick of ammunition, at least and at most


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


# Those that come over an edge: the post, from where (bornPos), the edge that they jump from (bornStepPos; without one they only
# walk in) and how many seconds it takes. The first two come through the window of the hall while Zev warns of them: one is already at the
# edge, the other one runs there. The next four come from above
LEAPS = {(-193.1, 117.6, 285.4): ((-200.2, 121.5, 272.8),) * 2 + (1.6,),
         (-193.3, 117.7, 283.1): ((-196.2, 119.0, 267.5), (-198.9, 120.9, 270.9), 3.2),
         (-213.0, 113.5, 257.0): ((-213.5, 127.0, 251.4),) * 2 + (1.5,), (-218.6, 114.3, 260.4): ((-219.4, 127.9, 254.8),) * 2 + (1.7,),
         (-223.6, 115.3, 261.9): ((-224.4, 129.0, 256.5),) * 2 + (1.9,), (-227.8, 115.9, 261.9): ((-227.3, 130.4, 263.0),) * 2 + (2.1,),
         (-407.3, 133.2, 141.6): ((-412.2, 133.4, 139.6), None, 1.5), (-407.4, 133.1, 144.2): ((-413.1, 133.2, 148.1), None, 1.8),
         (-559.3, 103.7, 318.0): ((-565.0, 106.0, 324.0), (-562.4, 104.8, 322.5), 2.0)}


# The doors of the level script, by their keys there: light that nobody gets through, and two shutters. STORY says when they open
HALL, BALCONY, EXIT, GRENADES, TUNNEL, THEATRE, BEHIND, SQUARE = (
    "NHV7Qx2wyX7koytunvJQX2", "thBVDyhmJFUGrEjgn2wyP3", "6TmXaYXmKRgyBx4CZRdrBB", "rHYnFFAvfZZMCeZpwmnCuN", "fv7jnyR52kGR3C4XzkFZVK",
    "mTSK7gyYThkruQv4wAKK8j", "Y2pxkG6FWZPKFzDyyu2te9", "d5uNijXVREdXmQ4TrgUvFh")
# The ships, by their keys, too: two that bring an enemy each to the square (post -> key), and two that fly over the city
SKIFFS = {(-553.3, 102.3, 725.3): "qQtSiX7LMehd6e9vDcKNsA", (-537.1, 102.7, 739.6): "SVDV9QC6qRy84ydmDQBzLG"}
SKIFF, TOMB_SHIP = "Common_Fallen_Skiff_Spawn_Normal", "M1_Fallen_TombShip"
SKIFF_MODEL, BELOW = "Common_Fallen_Skiff_Default_Normal", 60.0  # the same model as that of the skiff that brings the Walker; metres
FLIGHTS = [(1, "LECZcsETaYNw4mjcNnH5MY", (-450.9, 132.1, 681.3), (-748.4, 143.8, 1010.9)),  # after how many seconds, the key, and where
           (6, "kR3eZWumrXAgD6NPywFoUW", (-452.2, 133.3, 655.0), (-730.7, 133.8, 973.1))]  # it flies from and to (its path there)
# Zev's ways through the library, by their keys, too (docs/prologue.md, "Zev"), and what the player picks up
TO_GUN, TO_FIGHT, TO_BALCONY = "q2WHzBm5e7U9BXfAA4nm3U", "dtV6PukQBvzef6Qgca6MTT", "V9z3QYqgy8osZxFG8tDef6"
TO_STAIRS, UP_STAIRS, TO_GRENADES = "AeogaEDDMr8V34HcgkrzM3", "woUofkXwBjoVs7iXStnivd", "7XPYmwjJwXoNK8dzNVwWEW"
RIFLE_THERE, LAUNCHER_THERE, RELIC_THERE = "DEF5228urEaBWYnQijYMYa", "XrJFFqSJsTZvi6psbXtMtA", "LFjq7PZ7p73JhpdMmMcteJ"
# What shows where to jump: the start, the landing and the line between them
JUMPS = [("VryJKdrSQQb6yHFuzvDuom", "7yzBtFVT6ufZM32cMsiJgf", "Jvt3x2HAY5SGYjojYRELJE"),
         ("Vvcusvi6jmENPkcea3THrD", "WDCvvw3KbAmA2fw7yMnkE5", "oyQ4HdycgsZVh4iqexuHSX"),
         ("8HqrU3rFbo2f8kr2yq3qQ4", "2QTRygVRVstXvmGhBmDg4i", "qqBNfvbsnUKuvLmubWxQzZ")]
WORDS = {60030: 1, 60003: 0, 60004: 0, 60032: 2}  # the Old City Library, Ghosts, Lightbearers, Haven
DEAD = "Qaoe3ARyrjSUwdX4FJK8xB"  # the Lightbearer whose sword it was
TAKE, TAKE_RELIC = 138, 139  # InteractData: to get a weapon, or the sword, in this mission
TAKES, DRAWS, FORGETS = 1.2, 0.1, 60.0  # seconds until it is in his hands, until the film of the sword begins, and until he has it if he stands there and does not press the button
# The music of the mission: the client plays none by itself here. The bank has "section01" to
# "section16": the first is the length of the first film, 14 to 16 belong to the last one, and the others are in the order of the story
MUSIC = "music_m1.bnk", "play_m1_section{:02}"
SKIFF_COMES, SKIFF_GOES = "ShipEnterSlow45", "ShipLeaveSlow45"  # UConst.SpawnShipEnterAnim, .SpawnShipLeaveAnim, and how long they take:
SKIFF_LOADS, SKIFF_ENTERS, SKIFF_STAYS, SKIFF_LEAVES, SKIFF_DROPS = 1.5, 4.0, 3.0, 3.8, 1.5  # seconds; the last one is of who jumps down


def checkpoint(step):
    """The checkpoint at a saved step, or the last one before it: STORY can have changed since the character was saved."""
    if type(step) is not int or step < 0:
        return 0
    for i in range(min(step, len(STORY) - 1), -1, -1):
        if "back" in STORY[i]:
            return i
    return 0


def landing(step):
    """Where the player is put when he is taken to a step: (place, direction)."""
    return step.get("back") or step.get("land") or (step["at"], 0.0)


def door(place):
    """Where the enemy that belongs there comes from (a group stands around its post), or None: it is there already."""
    near = min(DOORS, key=lambda post: math.dist(post, place))
    if math.dist(near, place) > 2.5:
        return None
    x, y, z = DOORS[near]
    return x + place[0] - near[0] + random.uniform(-0.7, 0.7), y, z + place[2] - near[2] + random.uniform(-0.7, 0.7)


def leap(place, start, edge, seconds):
    """How an enemy arrives that jumps down from an edge, or without one walks in (BornInfo)."""
    how = {enemies.BORN_TYPE: strikes.JUMPS if edge else strikes.WALKS, enemies.BORN_FROM: list(start), enemies.BORN_TO: list(place)}
    return {**how, enemies.BORN_EDGE: list(edge)} if edge else how, seconds


# The three Shanks that the film of the sword shows, by their keys in the level script, and where it leaves them (MontageData)
FILM_SHANKS = {"2siPEsAvGxbp5cWo4PPhu3": (-490.6, 99.1, 557.7), "7wE26CtWGUAqBYSeLcSdzF": (-487.7, 99.1, 556.7),
               "nrnDLUEM7ZmgshxFX7Luqk": (-489.8, 98.4, 555.4)}
DEEP = 5.0  # metres below such a place: that is a fall
SWAPS, BLACK = 1.0, 2.0  # seconds until a thing with a button is there for sure, and until the screen is black for a film


# The mission, one step after another. A step has one of
#   movie   a TimelineMovieData key; goes on when it is over. With the objective `text` at `at` if the player is free meanwhile
#   talk    a conversation that fills the screen (DialogData key without VOICE); goes on when it is over
#   go      an objective text; goes on when the player is within `range` (4) metres of `at`
#   fight   an objective text; goes on when all `enemies` (prefab, place, direction[, hp]) are dead. `help`: others that
#           come when the first one has less than this share of its health, and leave when the step is over; a third value is the
#           place the first one goes to then. `guard`: while the first one lives, nothing hurts the others
#   freezes the scene of a movie leaves the player in slow motion, which we have to end
#   hold    seconds to go through, with the objective `text` at `at` and `waves`: (after how many seconds, enemies)
# and before that, if it has them:
#   quest   the title of the objectives from here on
#   zev     the place the Ghost appears at
#   both    a `go` that is over only when Zev has come to the end of his way, too
#   leads   the way that he goes ahead of the player from there, by its key in the level script (zev.py)
#   hides   he is gone, after so many seconds, or None: when he has come to the end of his way
#   picks   a `go` that is over when the player has picked up a thing that lies there, by its key in the level script
#   rest    seconds after the last enemy of a `fight`, if they are not PAUSE
#   gun     a weapon the player finds
#   skill   an ability the player learns
#   take    the player is put there, looking that way: (place, direction)
#   back    where the player comes back after a fall (place, direction), and `floor`, the height that counts as one
#   militia the soldiers of Haven appear (militia.py)
#   music   the piece of music from here on, by its number (MUSIC)
#   victory the piece from the death of the Walker on. The last film has its own
#   things  what lies there from here on, by its key in the level script (0), or is gone after so many seconds
#   loads   the Walker of the next fight is there already, hidden, so that the client has its models
#   actors  the enemies of the next fight that a film shows: the client waits for them (10 s) before it begins
#   doors   those that are open or shut from here on: {key in the level script: whether it is open}
#   flight  two ships of the Fallen fly over the city
#   scene   something happens in the background when the player passes a place: (the place, TimelineMovieData key)
#   marks   the effects of the level script that show where to jump, during this step
#   films   what happens far away, over and over, until the player gets there (sights.SCENES)
#   signs   what Zev shows above his head: (after how many seconds, image, for how many seconds)
#   words   what the button under the radar tells about, from here on (Sights.words)
#   guides  what the client explains: (after how many seconds, GuideInfo key)
#   panel   a small window that explains something: (after how many seconds, GuideScreenHalfUI key)
#   tip     a box in the world that explains something: (after how many seconds, GuideTipMessage key, place)
#   says    what one hears: (after how many seconds, DialogData key without VOICE)
#   shout   the same, but nobody else goes on speaking then
#   ends    what one hears when the last enemy of a `fight` is dead (DialogData key without VOICE)
# The places are those of the client's own level script of this mission (`Resurrection`, see docs/prologue.md); the
# client's copy names the groups and their order, but not how many enemies each has: that is from a recording, and close to
# DungeonMonstersData.
STORY = [
    {"movie": "iec_m1_intro_new", "back": ((-148.9, 111.4, 384.9), -2.46), "floor": 95,
     "doors": dict.fromkeys((HALL, BALCONY, EXIT, GRENADES, TUNNEL, THEATRE, SQUARE), False)},
    {"quest": "Resurrection", "go": "Follow Zev out of the library.", "music": 2,
     "take": ((-148.9, 111.4, 384.9), -2.46), "at": (-157.9, 113.2, 373.8), "zev": (-157.9, 113.2, 373.8), "leads": TO_GUN,
     "guides": [(3, LOOK), (7.5, MOVE)], "says": [(4.5, "02")]},
    {"go": "Follow Zev out of the library.", "guides": [(1, JUMP)], "says": [(1, "02_1")], "at": (-157.7, 113.4, 334.8),
     "scene": ((-157.7, 113.2, 351.9), "cj_m1_fallenpaguo_new")},
    {"go": "Pick up the militia soldier's weapon.", "picks": RIFLE_THERE, "says": [(0.5, "02_2")], "at": (-163.5, 113.4, 315.5), "back": ((-157.5, 113.4, 334.6), 2.985)},
    {"go": "Find a way out of the library.", "at": (-173.0, 115.2, 311.6), "music": 3, "gun": RIFLE, "leads": TO_FIGHT},
    {"go": "Find a way out of the library.", "at": (-182.5, 117.5, 299.5)},
    {"quest": "Escape", "fight": "Defeat the Fallen.", "back": ((-182.5, 117.5, 299.5), -2.376), "guides": [(1, FIRE)], "says": [(0.5, "02_3")], "hides": 3,
     "enemies": [(DREG, (-193.1, 117.6, 285.4), 51), (DREG, (-193.3, 117.7, 283.1), 39)]},
    {"fight": "Defeat the Fallen.", "says": [(0.5, "16")], "guides": [(1.5, RELOAD)], "rest": 0.1, "enemies": [
        (DREG, (-213.0, 113.5, 257.0), -72), (DREG, (-218.6, 114.3, 260.4), 69), (DREG, (-223.6, 115.3, 261.9), 68),
        (VANDAL, (-227.8, 115.9, 261.9), 60)]},
    {"quest": "Resurrection", "go": "Follow Zev out of the library.", "says": [(0.5, "02_4")], "doors": {HALL: True}, "at": (-259.7, 123.6, 307.3), "range": 7, "both": True,
     "zev": (-243.6, 120.3, 261.0), "leads": TO_BALCONY},
    {"talk": "04", "music": 4, "hides": 0},
    {"go": "Find a way out of the library.", "says": [(1.5, "04_1")], "music": 5, "words": WORDS, "guides": [(1, READ)], "doors": {BALCONY: True}, "leads": TO_STAIRS, "at": (-314.5, 111.7, 255.5), "back": ((-264.5, 122.2, 304.2), 0.086)},
    {"go": "Find a way out.", "at": (-293.3, 121.1, 225.1), "range": 6, "back": ((-316.3, 112.2, 258.5), 2.572), "floor": 106, "leads": UP_STAIRS,
     "guides": [(1, JUMP_UP)], "marks": JUMPS[0], "signs": [(0.5, sights.NOTICE, 2)], "says": [(0.5, "05")]},
    {"go": "Find a way out.", "at": (-292.1, 123.9, 194.7), "range": 6, "marks": JUMPS[1], "signs": [(0.3, sights.THUMB, 2)], "says": [(0.5, "05_2")]},
    {"go": "Find a way out.", "marks": JUMPS[2], "signs": [(0.3, sights.THUMB, 2)], "says": [(0.5, "05_3")], "at": (-328.1, 133.0, 181.8), "range": 7, "back": ((-293.9, 125.2, 185.1), -1.346)},
    {"quest": "Escape", "fight": "Defeat the Fallen blocking your way.", "back": ((-335.0, 130.4, 168.5), -2.666), "floor": 100, "guides": [(4, MELEE)], "signs": [(0.3, sights.HEART, 4)], "says": [(0.5, "13")], "hides": None,
     "enemies": [(WRETCH, (-357.2, 133.1, 133.1), 87), (WRETCH, (-377.7, 133.0, 142.6), 97)]},
    {"fight": "Defeat the Fallen blocking your way.", "says": [(0.5, "18")], "enemies": [
        (WRETCH, (-407.3, 133.2, 141.6), 81), (WRETCH, (-407.4, 133.1, 144.2), 90), (DREG, (-428.0, 133.4, 135.7), 93),
        (DREG, (-450.0, 133.2, 135.4), -1)]},
    {"fight": "Defeat the Fallen blocking your way.", "says": [(0.5, "15")], "enemies": [
        (VANDAL, (-448.2, 125.8, 158.0), 0), (DREG, (-450.9, 125.7, 167.4), 104), (DREG, (-445.3, 125.6, 166.1), 104)]},
    {"go": "Leave the library.", "music": 6, "doors": {EXIT: True}, "films": tuple(sights.SCENES), "at": (-450.0, 125.6, 178.0), "zev": (-450.1, 127.4, 154.9), "leads": TO_GRENADES,
     "back": ((-449.9, 125.6, 174.1), 0.208)},
    {"quest": "The Old City", "go": "Traverse the urban district of the Old City.", "at": (-477.6, 121.1, 258.4), "range": 8,
     "signs": [(1, sights.NOTICE, 4)], "says": [(2, "25")]},
    {"go": "Explore the building ahead.", "music": 7, "at": (-538.0, 124.3, 261.0), "back": ((-507.3, 118.6, 266.1), -1.578)},
    {"quest": "Old City", "go": "Take the grenade launcher.", "picks": LAUNCHER_THERE, "signs": [(0.5, sights.NOTICE, 2)], "says": [(1, "33")], "at": (-546.8, 125.1, 267.5)},
    {"fight": "Traverse the urban district of the Old City.", "gun": LAUNCHER, "back": ((-546.3, 125.1, 267.2), 0.051), "floor": 88, "panel": (1, POWER_WEAPONS), "tip": (5, POWER_AMMO, (-554.0, 115.0, 297.7)), "says": [(4, "38")],
     "doors": {GRENADES: True}, "hides": 0, "enemies": [
        (DREG, (-554.0, 114.0, 297.7), 177), (DREG, (-558.7, 103.6, 316.0), 165), (VANDAL, (-559.3, 103.7, 318.0), 143)]},
    {"fight": "Traverse the urban district of the Old City.", "back": ((-558.5, 104.8, 332.0), 0.136), "enemies": [
        (DREG, (-549.5, 97.4, 363.5), -106), (VANDAL, (-554.2, 97.5, 355.4), -179), (SHANK, (-556.2, 98.5, 355.4), -179),
        *some(2, SHANK, (-551.4, 98.5, 354.6), -147)]},
    {"go": "Traverse the urban district of the Old City.", "at": (-540.7, 96.0, 431.7), "things": {DEAD: 0, RELIC_THERE: 0}, "music": 8, "range": 7, "doors": {TUNNEL: True},
     "says": [(0.5, "34"), (6, "43")],
     "back": ((-550.0, 99.5, 378.1), 0.185)},
    {"fight": "Traverse the concert hall.", "music": 9, "back": ((-542.2, 96.0, 473.2), 0.554), "enemies": [
        *some(2, WRETCH, (-533.1, 96.4, 497.7), 173), *some(2, WRETCH, (-531.0, 96.4, 497.5), 173)]},
    {"go": "Traverse the concert hall.", "at": (-499.4, 102.7, 522.6), "range": 6},
    {"movie": "cj_m1_ghostsaomiaobajian", "text": "Wait for Zev to examine the dead Lightbearer.", "at": (-498.6, 97.1, 543.2), "timeout": 20,
     "back": ((-499.6, 100.3, 513.7), 0.136), "actors": FILM_SHANKS},
    {"go": "Pick up the relic.", "picks": RELIC_THERE, "at": (-498.6, 97.1, 543.2)},
    {"movie": "iec_m1_wanjiabajian_new", "things": {RELIC_THERE: BLACK}},
    {"fight": "Defeat the incoming Fallen.", "skill": FLAMES_SKILL, "music": 10, "guides": [(2, ABILITY)], "hides": 0, "enemies": [
        (SHANK, at, -157) for at in FILM_SHANKS.values()]},
    {"fight": "Defeat the incoming Fallen.", "guides": [(0.5, ABILITY)], "says": [(0.5, "97")], "enemies": [
        *some(3, SHANK, (-498.6, 98.6, 553.4), -174), *some(3, SHANK, (-499.9, 98.6, 556.6), -179)]},
    {"fight": "Defeat the incoming Fallen.", "enemies": [
        *some(3, SHANK, (-503.5, 98.9, 556.4), 157), *some(3, SHANK, (-493.1, 99.1, 554.6), -130)]},
    {"fight": "Defeat the incoming Fallen.", "says": [(0.5, "72")], "enemies": [
        (DREG, (-481.6, 104.3, 573.6), -164), (DREG, (-483.3, 104.6, 576.0), -160), (VANDAL, (-480.8, 105.2, 579.8), -164),
        (ELITE, (-487.4, 105.5, 583.4), -164)]},
    {"go": "Head toward Haven.", "music": 11, "at": (-499.0, 106.9, 603.6), "range": 6, "doors": {THEATRE: True}, "says": [(1, "75")]},
    {"go": "Head toward Haven.", "music": 12, "at": (-517.9, 100.2, 700.1), "range": 8, "back": ((-499.2, 106.8, 607.3), 0.116), "militia": True,
     "flight": True, "says": [(3, "79")]},
    {"fight": "Help the Haven Militia to repel the Fallen combatants.", "back": ((-518.5, 97.6, 700.7), -0.531), "doors": {BEHIND: False}, "loads": True, "says": [(0.5, "82"), (12, "82_2")], "ends": "89", "enemies": [
        (DREG, (-531.8, 101.2, 724.1), 149), (DREG, (-537.6, 100.7, 721.4), 108), *some(4, SHANK, (-538.2, 102.0, 726.0), 136),
        (ELITE, (-535.8, 100.4, 722.3), 143)]},
    {"fight": "Defeat the Fallen Walker.", "victory": 13, "rest": 6.5, "tip": (11.5, LEGS, (-550.8, 104.0, 742.2)), "enemies": [(WALKER, (-550.8, 102.6, 742.2), 140)], "doors": {SQUARE: True}, "shout": (8.5, "90"), "help": [
        (0.66, [*some(3, SHANK, (-549.3, 103.0, 726.4), 88), *some(3, SHANK, (-534.6, 104.6, 737.1), 157),
               *some(2, WRETCH, (-557.2, 102.5, 732.7), 108), *some(2, WRETCH, (-543.6, 102.7, 747.1), 177)]),
        (0.33, [(ELITE, (-553.3, 102.3, 725.3), 172), (ELITE, (-537.1, 102.7, 739.6), 172),
               *some(3, SHANK, (-553.2, 103.8, 727.6), 172), *some(3, SHANK, (-534.1, 105.6, 740.5), 172)])]},
    {"movie": "iec_m1_outro_new"},
]
M1, M2 = 602201, 601901  # DungeonData
MISSIONS = {M1: STORY, M2: unsheathed.STORY}


def story_of(dungeon):
    """The course of a mission: one that is written down here, or one that is made from its level script (missions.plan). Of a strike that is
    written down strikes.py takes care."""
    return MISSIONS.get(dungeon) or ([] if dungeon in strikes.COURSES else missions.plan(dungeon) or nine.plan(dungeon))


def begin(dungeon):
    """Where the player begins a mission that is made from its level script. The others begin at the first place of their map."""
    return missions.begin(dungeon) if dungeon not in MISSIONS else None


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


def target(position, reach):
    """What an objective to go somewhere needs."""
    return {"targetType": 1, "position": list(position), "shapeType": 1, "range": reach}


class Prologue:
    """Part of GateSession. Its state is made by prologue_init."""

    # A delayed restore selects an index before that step accepts completions.
    _step_owner = None

    def prologue_init(self):
        self.monsters = {}  # enemies: entity id -> hp
        self.parts = {}  # the turrets of a tank and the like: entity id -> (that of the enemy, prefab)
        self.full = {}  # and at the beginning
        self.places = {}  # where each one stands (they do not walk)
        self.grenades = set()  # the numbers of those in the air
        self.position, self.yaw = None, 0.0  # where the player is, and which way he looks
        self.mission = None  # the dungeon whose story runs
        self.step = -1
        self.node = None  # id of the objective on screen
        self.zev, self.militia, self.sights = zev.Zev(self), militia.Militia(self), sights.Sights(self)
        self.acts = courses.Acts(self)
        self.meets = False  # he is there, and waits for Zev
        self.staged = -1  # the step whose `scene` he has seen
        self.taking, self.waits = None, False  # the thing that he is to pick up, and whether he stands there
        self.quest = ""
        self.fight = []  # the enemies of this step
        self.helpers, self.to_come = [], []  # and the `help` that has come, and that has not
        self.back, self.floor = None, -1000.0
        self.doors = {}  # those of the first mission: key in the level script -> entity id
        self.things = {}  # what lies there: key in the level script -> entity id
        self.waiting = []  # the Walker, hidden until its fight, and a skiff for its model
        self.actors = {}  # the enemies that wait behind the scenes: entity id -> where the film leaves them
        self.ships = set()  # what the client takes for an enemy, but nobody can hurt: entity ids
        self.gates = {}  # those of the Vex: entity id -> (where it leads, direction)
        self.frozen = False
        self.fell, self.falls = 0.0, 0  # when that was, and how often in this step
        self.stood = collections.deque(maxlen=5)  # where he had ground under his feet: (place, direction), the last one at the end
        self.air = 0.0  # when he was in the air last
        self.brought = self.hole = None  # where he was taken, until he stands there; a place that has no ground
        self.apart = False  # the enemies of this fight are where he cannot get
        self.lines, self.spoken = [], None  # the DialogData keys that one is still to hear, and the one that he hears now
        self.guides, self.reads = set(), 0.0  # what the client explains now, and until when nothing hurts him because he reads it
        self.way = math.inf, 0.0, 0.0  # to the next point: how close he has been, seconds that he has walked since, and when he moved last
        self.slot, self.ammo = "", {}  # the weapon in the hands; slot -> [uid, weapon, bullets loaded, in reserve]
        self.weapons = {}  # those the player owns: uid -> record
        self.shot = 0  # the number of the player's last shot
        self.equipped = {}  # slot -> (uid, weapon)

    @property
    def story(self):
        return story_of(self.mission)

    @property
    def beginner(self):
        """In the first mission the player has only what he finds, and the sword and the fist are a strike of ours."""
        return self.mission == M1

    def begin_mission(self, dungeon):
        """The player is on the way to another place. dungeon: DungeonData key, None in the open world."""
        before, self.mission, self.step = self.mission, dungeon if story_of(dungeon) else None, -1
        if self.mission or before and not dungeon:  # else the client goes on showing the quest, not the objectives of the mission
            self.set_props(self.avatar_id, {"Dungeon_dgNo": self.mission or 0})
        self.node = self.taking = self.back = None
        self.acts.over()
        self.acts = courses.Acts(self)
        self.staged = -1
        self.zev.forget()
        self.militia.forget()
        if self.sights.told:
            self.sights.words({})
        self.sights.forget()
        self.way = math.inf, 0.0, 0.0
        self.fight, self.helpers, self.to_come, self.floor = [], [], [], -1000.0
        self.stood.clear()
        self.brought, self.hole, self.apart = None, None, False
        self.doors, self.ships = {}, set()
        self.things, self.actors, self.waiting = {}, {}, []
        self.lines, self.spoken = [], None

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
        story = self.story
        if self.beginner:  # the first mission is saved before its objective goes: if that fails, he can do it again
            if not self._active_prologue():
                return
            if number >= len(story):
                self.leave_prologue()
                return
            if "back" in story[number] and (not restoring or self.avatar.get("prologue_step") != number):
                self._save_progress(number)
        self._retire_step()
        self.step = number
        if self.step >= len(story):
            self.finish()
            return
        step = story[self.step]
        self.quest = step.get("quest", self.quest)
        self.back, self.floor = step.get("back", self.back), step.get("floor", self.floor)
        for spot, _ in (step[key] for key in ("back", "take") if key in step):  # where he stands is not a fall yet
            self.floor = min(self.floor, spot[1] - DEEP)
        self.way = math.inf, 0.0, 0.0
        self.falls, self.meets = 0, False
        self.log(f"prologue: step {self.step} {json.dumps(step)[:200]}")
        if "back" in step:  # a checkpoint fills the reserve
            for slot, ammo in self.ammo.items():
                if slot != strikes.HAND:  # there is no reserve for what he has found
                    ammo[3] = magazine(ammo[1])[1]
                    self.show_ammo(slot)
        if "take" in step:  # there is no way for him (missions.py)
            self.hole = None
            self.teleport(*step["take"])
        self.place_zev(step)
        if "music" in step:
            self.play_music(step["music"])
        if "picks" in step or self.taking:
            self.offer(step.get("picks"))
        self.lay(step.get("things", {}))
        if "actors" in step:
            self.cast(step["actors"])
        if "loads" in step:
            self.prepare(self.story[self.step + 1]["enemies"])
        if "gun" in step:
            self.give_weapon(step["gun"])
        if "skill" in step:
            self.learn(step["skill"])
            self.frozen = True
        if "militia" in step:
            self.militia.come()
        if self.beginner:
            self.sights.mark(step.get("marks", ()))
            self.sights.begin(step.get("films", ()))
            self.sights.signs(step.get("signs", ()))
        if "words" in step:
            self.sights.words(step["words"])
        self.set_doors(step.get("doors", {}))
        self.lines = []  # nobody goes on about what is over
        if "movie" in step:
            self.hush()
        for wait, line in step.get("says", []):
            self.later(wait or 0.1, self.step, functools.partial(self.say, VOICE + line))
        if "shout" in step:
            self.later(step["shout"][0], self.step, functools.partial(self.shout, step["shout"][1]))
        if "flight" in step:
            for wait, *flight in FLIGHTS:
                self.later(wait, self.step, functools.partial(self.fly, *flight))
        if "movie" in step:
            self.play_movie(step["movie"])
            if "text" in step:
                self.start_node(NODE_TARGET_POS, self.quest, step["text"], **target(step["at"], 1))
        elif "talk" in step:
            self.hush()
            self.say(VOICE + step["talk"])
        elif "go" in step:
            self.start_node(NODE_TARGET_POS, self.quest, step["go"], **target(step["at"], step.get("range", 4)))
        elif "fight" in step:
            self.fight = self.act(step["enemies"]) or (
                self.wake if "loads" in self.story[self.step - 1] else self.enter)(step["enemies"])
            self.to_come = list(step.get("help", []))
            self.show_fight(step["fight"])
        elif "hold" in step:
            self.start_node(NODE_TARGET_POS, self.quest, step["text"], **target(step["at"], 1))
            for wait, enemies in step["waves"]:
                self.later(wait or 0.1, self.step, functools.partial(self.reinforce, enemies))
            self.later(step["hold"], self.step, self.held)
        for wait, guide in step.get("guides", []):
            self.later(wait, self.step, functools.partial(self.explain, guide))
        if "panel" in step:
            self.later(step["panel"][0], self.step, functools.partial(self.show_panel, step["panel"][1]))
        if "tip" in step:
            self.later(step["tip"][0], self.step, functools.partial(self.show_tip, *step["tip"][1:]))
        self.acts.begin(step)
        self._step_owner = self.avatar  # from now on it takes what the player does
        self.later(step.get("timeout", 300 if {"movie", "talk", "chat"} & step.keys() else 0), self.step, self.next_step)

    def _step_open(self):
        """Whether the step takes what the player does: not yet while a checkpoint is being restored (resume)."""
        return 0 <= self.step < len(self.story) and self._step_owner is self.avatar

    def _retire_step(self):
        self._step_owner = None
        self.end_node()
        self.unfreeze()
        for monster in self.helpers:
            self.remove_entity(monster)
        self.helpers, self.to_come = [], []

    def say(self, line=None):
        """Somebody says something, when the others have finished (DialogComponent._OnDialogDictSet)."""
        if line:
            self.lines.append(line)
        if self.lines and not self.settled:  # behind the loading screen it would be lost
            self.later(1, self.step, self.say)
        elif self.lines and not self.spoken:
            line = self.spoken = self.lines.pop(0)
            self.quests.talks.add(line)
            self.set_attr(self.avatar_id, ["Dialog_dialogData", line], {"id": line, "fromType": 0, "entityID": ""})
            if line != self.talking():  # if the client never says so
                asyncio.get_running_loop().call_later(LONGEST, self.said, line)

    def shout(self, line):
        """Somebody says something that is more important than what the others are saying."""
        self.lines = []
        self.hush()
        self.say(VOICE + line)

    def said(self, line):
        """The client has finished with it."""
        if line == self.spoken:
            self.hush()
            if line == self.talking():
                self.next_step()
            else:
                self.say()

    def talking(self):
        """The conversation of this step, if it is one."""
        step = self.story[self.step] if 0 <= self.step < len(self.story) else {}
        return VOICE + step["talk"] if "talk" in step else step.get("chat")

    def pick(self, lines):
        """One of these lines, if this is the mission that has them, and nobody else speaks."""
        if self.beginner and not self.spoken and not self.lines:
            self.say(VOICE + random.choice(lines))

    def hush(self):
        line, self.spoken = self.spoken, None
        if line:
            self.quests.talked(line)

    def explain(self, guide):
        """The client explains something, if the player has not followed it before."""
        if not self.settled:  # behind the loading screen it would be lost
            self.later(1, self.step, functools.partial(self.explain, guide))
            return
        if guide not in self.avatar.get("guides", []) and not self.combat.dead:
            self.entity_call("Guide.TriggerGuide", guide, 0, False, {}, eid=self.avatar_id)
            self.explains(guide)

    def explains(self, guide):
        self.guides.add(guide)
        if guide != JUMP_UP:  # that one has a button to close it
            asyncio.get_running_loop().call_later(HINT, self.stop_explaining, guide)

    def stop_explaining(self, guide):
        """A hint does not go away by itself if the player does not follow it."""
        if guide in self.guides:
            self.guides.remove(guide)
            self.entity_call("Guide.OnGuideFinish", guide, False, eid=self.avatar_id)

    def show_panel(self, panel):
        self.entity_call("Guide.ScreenHalfGuideFromServer", {"res": [panel]}, eid=self.avatar_id)

    def show_tip(self, tip, place):
        """AddSceneTips: whose, place, bone, kind, text, whether to remove it, second place, offset, shape, shader."""
        if tip == LEGS and any(e.walker and e.walker.falls for e in self.enemies.alive()):
            return  # he knows already, and it would hide the core
        place = list(place)
        self.entity_call("Guide.AddSceneTips", "", place, "", TIP_POS, tip, False, place, [0.0, 0.0, 0.0], "", "", eid=self.avatar_id)

    def guided(self, guide):
        """The player has followed it."""
        self.guides.discard(guide)

    def cs_Guide__ClientTriggerGuidance(self, eid, guide, *rest):
        """The client goes on with the next one by itself (nextGuideID)."""
        if self.beginner:
            self.explains(guide)

    def cs_Guide__Pause(self, eid, guide, *rest):
        """He reads something that fills the screen. The live server stopped the enemies meanwhile; here they do not hurt him."""
        self.reads = time.monotonic() + READING

    def cs_Guide__Resume(self, eid, guide, *rest):
        self.reads = 0.0

    def enter(self, group, above=None):
        """The enemies of a fight, with the health of the tables. If they wait where he cannot get, they come to him. above: where
        they jump down from, if LEAPS does not say it."""
        shift = self.nearer(group[0][1]) if self.hole else (0.0, 0.0, 0.0)
        come = []  # all of them are looked up before the first one is there: a fight is not left half made
        for prefab, place, yaw, *hp in group:
            prefab = self.shields.kind(prefab)
            at = tuple(a + b for a, b in zip(place, shift))
            way = (above, above, SKIFF_DROPS) if above else LEAPS.get(place) if self.beginner else None
            arrival, looks = way and leap(at, *way), {}
            if prefab == WALKER and self.beginner:
                arrival = {enemies.BORN_TYPE: walker.BY_SHIP, enemies.BORN_FROM: list(at), enemies.BORN_TO: list(at)}, walker.ARRIVES
                looks = {"focusDir": math.radians(yaw)}  # the skiff flies where it looks: without this it turns to 0 meanwhile
            health = hp or [combat.health(prefab, self.combat.scene, self.combat.level) * self.cordon.harder()[0]]
            combat.gun(prefab, self.combat.scene, self.combat.level)
            come.append((prefab, at, yaw, health, door(place), arrival, looks))
        return [self.enemies.add(prefab, at, yaw, *health, door=way_in, arrival=arrival, **looks)
                for prefab, at, yaw, health, way_in, arrival, looks in come]

    def nearer(self, place):
        """From there to a place BESIDE metres away from the player."""
        away = max(math.dist(place, self.position), BESIDE)
        return tuple((a - b) * (1 - BESIDE / away) for a, b in zip(self.position, place))

    def held(self):
        """A fight or the time of a defence is over; a dead player gets up first."""
        if self.combat.dead:
            self.later(1, self.step, self.held)
        else:
            self.next_step()

    def reinforce(self, enemies):
        self.helpers += self.enter([enemy for enemy in enemies if enemy[1] not in SKIFFS])
        for enemy in enemies:
            if enemy[1] in SKIFFS:
                self.bring(enemy)

    # ---- the doors and the ships of the first mission ----
    def set_doors(self, doors):
        for key, opened in doors.items():
            thing = missions.script(M1).get(key)
            if thing is None:  # its level script has not been saved (tools/gamedata.py)
                continue
            shut, up = (strikes.SHUT, strikes.OPEN) if thing["Type"] == "EffectDoor" else (SHUTTER_DOWN, SHUTTER_UP)
            state = up if opened else shut
            if key in self.doors:
                self.set_props(self.doors[key], {"Status_state": state})
            else:
                self.doors[key] = self.create_in_space(thing["Type"], {
                    **missions.ids(missions.script(M1), key), "charid": thing["Property"]["charid"], "Status_state": state}, thing["Property"]["position"])

    def ship(self, cls, prefab_id, key, position, yaw=None):
        """A ship of the Fallen. Nobody can hurt it."""
        things = missions.script(M1)
        if key not in things or prefab_id not in table("BasePrefab/MonsterPrefab"):
            return None
        known = missions.ids(things, key)
        if yaw is not None:
            known["rotation"] = [0.0, yaw, 0.0]
        eid = self.create_monster(prefab_id, position, cls=cls, **known)
        for of in (self.monsters, self.full, self.places):
            del of[eid]
        self.ships.add(eid)
        return eid

    def bring(self, enemy):
        """A skiff brings an enemy to the square: it comes, somebody jumps down, and it leaves."""
        prefab, place, yaw = enemy[:3]
        key = SKIFFS[place]
        above = missions.script(M1).get(key, {}).get("Property", {}).get("position")
        skiff = above and self.ship("SpawnShip", SKIFF, key, above)
        if not skiff:
            self.helpers += self.enter([enemy])
            return
        call = asyncio.get_running_loop().call_later
        there = SKIFF_LOADS + SKIFF_ENTERS
        call(SKIFF_LOADS, self.order, skiff, {"enterAnim": SKIFF_COMES})
        self.later(there, self.step, functools.partial(self.drop, prefab, place, yaw, above))
        call(there + SKIFF_STAYS, self.order, skiff, {"leaveAnim": SKIFF_GOES})
        call(there + SKIFF_STAYS + SKIFF_LEAVES, self.remove_entity, skiff)

    def order(self, ship, props):
        if ship in self.guids:
            self.set_props(ship, props)

    def drop(self, prefab, place, yaw, above):
        """An enemy jumps down from a ship."""
        self.helpers += self.enter([(prefab, place, yaw)], above)

    def fly(self, key, start, end):
        """A ship flies from one place to another, and is gone."""
        if ship := self.ship("MonsterShip", TOMB_SHIP, key, start, math.degrees(enemies.direction(start, end))):
            self.enemies.fly(ship, start, end)

    def unfreeze(self):
        """The scene of the sword leaves the player frozen, holding it, until the server says otherwise: the first
        use of the ability does (the client's OnMontageFreeze cue and Movie.FreezeTime)."""
        if self.frozen:
            self.frozen = False
            self.go_on()

    def go_on(self):
        self.entity_call("Movie.FreezeTime", False, eid=self.avatar_id)

    def finish(self):
        if not self.beginner:
            self.log(f"mission {self.mission}: won")
            if self.nine.tower:
                self.nine.cleared()
                return
            if self.strikes.gameplay:
                self.strikes.won()
                return
            self.start_node(NODE_TARGET_POS, self.quest, "Mission Complete", **target(self.position, 1))
            self.later(5, self.step, self.leave_mission)
            return
        self.leave_prologue()

    def leave_mission(self):
        """Back to the place that DungeonData names, unless the quest has somewhere else to go."""
        dungeon = self.mission
        self.end_node()
        self.quests.won(dungeon)
        if self.mission == dungeon:
            self.go_out()

    def go_out(self):
        """The player leaves the mission, at the end or by the door on the right of the screen."""
        space, (*place, yaw) = table("DungeonData")[str(self.mission)].get("exitPosition") or (100101, (*gate.SPAWN, 0.0))  # else to Haven
        self.enter_space(space, place, yaw)

    def leave_prologue(self):
        """The mission is over: the player logs in again and gets the role screen. The client does it by itself when
        it is put out for this reason (UConst.AvatarKickoutReason, LoginManager.OnUnDoneAvatarLogin)."""
        if not self._active_prologue():
            return
        self._save_progress(None)
        self._retire_step()
        self.step = len(self.story)
        self.log("prologue: end of the story")
        self.entity_call("OnKickout", "M2Done", eid=self.avatar_id)

    def _schedule(self, seconds, step, what):
        """what() after some seconds, if the story is still at that step. In the first mission a timer also belongs to the role and to
        the checkpoint that it was set at: it can outlive the role screen, or another role that is taken instead."""
        avatar, first = self.avatar, self.beginner
        saved = avatar.get("prologue_step")

        def run():
            if self.step == step and (not first or self.avatar is avatar and avatar.get("prologue_step") == saved
                                      and self._active_prologue()):
                what()

        asyncio.get_running_loop().call_later(seconds, run)

    def later(self, seconds, step, what):
        """what() after some seconds, if the story is still at that step."""
        if seconds:
            self._schedule(seconds, step, what)

    @property
    def rides(self):
        """He has some way to go in a mission that he rides through (missions.plan)."""
        return 0 <= self.step < len(self.story) and "ride" in self.story[self.step]

    @property
    def watching(self):
        """A film of a mission is on. The client shows another part of the map for it, and the player can fall where he stands."""
        return 0 <= self.step < len(self.story) and "movie" in self.story[self.step]

    def play_movie(self, movie, kind=0):
        """The client listens to the fields of Movie_curMovie, not to the property. movieType 0 is a TimelineMovieData key, 1 a video."""
        self.set_attr(self.avatar_id, ["Movie_curMovie", "movieType"], kind)
        self.set_attr(self.avatar_id, ["Movie_curMovie", "movieID"], movie)

    def cs_Movie__PlayMontageOver(self, eid, movie, *rest):
        if self.sights.over(movie):
            return
        self.set_attr(self.avatar_id, ["Movie_curMovie", "movieID"], "")
        self.strikes.film_over(movie)
        self.quests.film_over(movie)
        if movie and self._step_open() and self.story[self.step].get("movie") == movie:
            before = self.firm
            self.next_step()
            fell = self.mission not in MISSIONS and (not self.landed or self.position[1] < self.floor)  # the floor of the step after the film
            taken = table("TimelineMovieData").get(movie, {}).get("endPos") or self.step < len(self.story) and "take" in self.story[self.step]
            if fell and not taken and self.firm:
                self.teleport(*(before or self.firm))
        if any(step.get("movie") == movie and "freezes" in step for step in self.story):
            # a moment after this the client stops the time. Once it goes on, the scene ends (and stops it) once more
            asyncio.get_running_loop().call_later(0.2, self.go_on)

    def cs_Movie__TeleportWhenClientMovieEnd(self, eid, movie, *rest):
        """The film ends somewhere else (endPos), too far away for the client to put the player there by itself."""
        film = table("TimelineMovieData").get(movie, {})
        if film.get("endPos"):
            there = tuple(film["endPos"]), math.radians(film["playerEndYawPitch"][0]) if film.get("playerEndYawPitch") else self.yaw
            self.stood.append(there)
            self.teleport(*there)

    def start_node(self, kind, title, text, **more):
        """An objective: its text on the left and its marks in the world."""
        self.node = f"prologue{self.step}"
        self.entity_call("Task.StartEtsTaskNode", self.node, kind, {
            "taskTitle": title, "nodeTitle": title, "nodeDesc": text, "style1_type": "Text", "guideModType": 1, **more}, {}, eid=self.avatar_id)

    def resume(self, number):
        """Go on from a checkpoint after a new login, with what the player had found by then."""
        if not self._active_prologue():
            return
        saved = self.avatar.get("prologue_step")
        # The story can have changed since the character was saved: only the checkpoint at the saved step, or the last one before it.
        if (type(saved) is not int or type(number) is not int or not 0 <= number < len(self.story)
                or number > saved or "back" not in self.story[number]
                or (number != saved and checkpoint(saved) != number)):
            return
        self._step_owner = None  # the step does not take what the player does before it has begun (next_step)
        self.step, wait, doors, ghost, ghosts, music, things, words = number, 0, {}, {}, {"zev", "leads", "hides"}, None, {}, None
        for step in self.story[:number]:
            self.quest = step.get("quest", self.quest)
            self.back, self.floor = step.get("back", self.back), step.get("floor", self.floor)
            if ghosts & step.keys():
                ghost = step if "hides" not in step else {}
            if "gun" in step:  # one after the other: each has to be drawn
                self._schedule(wait, number, functools.partial(self.give_weapon, step["gun"]))
                wait += 4
            if "skill" in step:
                self.learn(step["skill"])
            if "militia" in step:
                self.militia.come()
            doors.update(step.get("doors", {}))
            things.update(step.get("things", {}))
            music = step.get("music", music)
            words = step.get("words", words)
        self.set_doors(doors)
        self.lay({key: gone for key, gone in things.items() if not gone})
        if music and "music" not in self.story[number]:
            self.play_music(music)
        if words:
            self.sights.words(words)
        if not ghosts & self.story[number].keys():
            self.place_zev(ghost)
        self.later(wait or 0.1, number, functools.partial(self.next_step, number, restoring=True))

    def show_fight(self, text):
        """The objective of a fight. The client itself marks every enemy of these kinds (killType 2) that is alive."""
        enemies = self.story[self.step]["enemies"]
        self.end_node()
        self.start_node(NODE_KILL_MONSTER, self.quest, text, killType=2, num=len(enemies),
                        prefabIDs=sorted({self.shields.kind(prefab) for prefab, *_ in enemies}))

    def play_music(self, number):
        """The client starts the music when it hears of the first piece, and goes over to each one that comes after it."""
        bank, piece = MUSIC
        self.entity_call("Audio.PlayAudioByBank", bank, piece.format(number), [], False, self.spaceno, eid=self.avatar_id)

    def end_node(self):
        if self.node:
            self.entity_call("Task.EndEtsTaskNode", self.node, True, eid=self.avatar_id)
            self.node = None

    def cs_Task__TryFinishEtsTaskNode(self, eid, node, *rest):
        if node and node == self.node and not self.taking and self._step_open() and "go" in self.story[self.step]:  # "Mission Complete" is after the last
            self.there()

    def there(self):
        """The player is where he is to go. Once is enough, also if he has to wait for Zev."""
        if "both" in self.story[self.step] and self.zev.points:
            if not self.meets:
                self.meets = True
                self.later(0.1, self.step, self.met)
        else:
            self.next_step()

    def met(self):
        self.meets = False
        self.there()

    def on_game_update_pos_info(self, f):
        """Ten times a second while the player moves: {1: id, 2: PositionInfo {4: Vector3, 5: Vector3, the direction}}."""
        whose = self.avatar_id, self.sparrow.ridden, self.acts.ride and self.acts.ride.sparrow
        if f.get(1, [b""])[0] not in whose or not self.arrived:  # on the way, it is one in the old place
            return
        info = gate.pb_parse(f[2][0])
        if 4 not in info:
            return
        at = gate.pb_parse(info[4][0])
        self.position = tuple(gate.pb_float(at[i][0]) if i in at else 0.0 for i in (1, 2, 3))
        yaw = gate.pb_parse(info[5][0]) if 5 in info else {}
        self.yaw = gate.pb_float(yaw[1][0]) if 1 in yaw else 0.0
        if self.platforms.on:  # then it is his place on the platform
            self.position, self.yaw = self.platforms.stands(self.position), self.yaw + self.platforms.on.yaw
        self.platforms.feel()
        self.others.moved(gate.pb_float(info[6][0]) if 6 in info else 0.0)
        if os.environ.get("DRGATE_CONSOLE"):
            self.log(f"position {self.position} {self.yaw}")
        self.gets_somewhere()

    def gets_somewhere(self):
        """The player is in another place now, on his feet or on a platform."""
        step = self.story[self.step] if self._step_open() else {}
        self.feel_ground()
        if self.beginner and self.step >= 0:
            self.sights.pass_by(self.position)
        if "scene" in step and self.staged != self.step and math.dist(self.position, step["scene"][0]) < 4:
            self.staged = self.step
            self.play_movie(step["scene"][1])
        if self.position[1] < self.floor and self.back and not self.combat.dead and time.monotonic() > self.fell + 2:
            self.log("prologue: fell, back to the last checkpoint")
            self.teleport(*self.comeback())
        elif self.hole and not self.combat.dead:
            self.go_around(step)
        elif "go" in step and math.dist(self.position, step["at"]) < step.get("range", 4):
            if not self.taking:
                self.there()
            elif not self.waits:
                self.waits = True
                self.later(FORGETS, self.step, self.next_step)
        elif "go" in step and self.mission not in MISSIONS:
            self.search_way(step)
        elif "fight" in step and self.mission not in MISSIONS:
            self.search_enemies()

    # ---- a mission that is made from its level script: nobody has checked whether the player gets everywhere ----
    def furnish(self):
        """The launch pads and the gates of the Vex (missions.ways), the lifts and the moving platforms."""
        self.gates, place = {}, self.mission or self.strikes.game in (self.leviathan, self.trove) and self.dungeon
        things = missions.script(place) if place and place not in MISSIONS else {}
        self.platforms.furnish(things, place if things else 0)
        for key, (at, to, yaw) in missions.ways(place).items() if things else ():
            if things[key]["Type"] == missions.GATE:
                gate_ = self.create_in_space(missions.GATE, {
                    **missions.ids(things, key), "targetPos": list(to), "targetDirection": yaw, "Status_state": GATE_OPEN}, at)
                self.gates[gate_] = to, yaw
            else:
                self.create_in_space(things[key]["Type"], {
                    **missions.ids(things, key), **{name: things[key]["Property"][name] for name in PAD_KNOWS if name in things[key]["Property"]},
                    "Status_state": PAD_WORKS}, at)

    def cs_GetOnPlatform(self, eid, x, y, z, *rest):
        self.platforms.get_on(eid, x, y, z)

    def cs_GetOffPlatform(self, eid, x, y, z, *rest):
        self.platforms.get_off()

    def cs_OnEnterGate(self, eid, who, *rest):
        """The player goes through a gate of the Vex."""
        if eid in self.gates:
            self.teleport(*self.gates[eid])

    def touch_ground(self):
        """The client says that he has taken off, or landed (Behavior.OnLandedChanged). If he stands still then, it says nothing more."""
        self.air = time.monotonic()
        asyncio.get_running_loop().call_later(FIRM + 0.1, self.feel_ground)

    def feel_ground(self):
        """Remembers where he had ground under his feet."""
        now = time.monotonic()
        if not self.mission or self.mission in MISSIONS or self.watching:
            return
        if not self.landed or self.combat.dead or self.platforms.on:
            self.air = now
        elif now - self.air > FIRM:
            self.brought = None
            if self.stood and math.dist(self.stood[-1][0], self.position) < BESIDE:
                self.stood.pop()
            self.stood.append((self.position, self.yaw))

    @property
    def firm(self):
        """Where he had ground under his feet last, or else the last return point."""
        return self.stood[-1] if self.stood else self.back

    def cs_UpdateSafePos(self, eid, place, *rest):
        """The client says where he had ground under his feet last, and wants to hear it from the server: if he dies in the air, his Ghost
        waits there, and only then can he come back."""
        self.set_props(self.avatar_id, {"lastsafepos": place})

    def comeback(self):
        """Where he comes back after a fall: (place, direction). If he falls from there as well, it is a platform that we do not know: then it
        is where he stood last, or else what comes next, and he goes on without that platform (go_around)."""
        self.fell = time.monotonic()
        if self.watching and self.mission not in MISSIONS:  # it is the film's fault
            return self.firm
        self.falls += 1
        if self.mission and self.mission not in MISSIONS and (self.brought or self.falls >= FALLS):
            self.hole = self.brought or self.back[0]
            spots = [*reversed(self.stood), *(landing(step) for step in self.story[self.step + 1:] if "at" in step)]
            self.back = next((spot for spot in spots if math.dist(spot[0], self.hole) > BESIDE), self.back)
            self.apart = True
            self.log(f"mission {self.mission}: no ground at {self.hole}, back to {self.back[0]}")
        return self.back

    def go_around(self, step):
        """There is a place without ground. The player does not have to get to what is around it, and the enemies there come to him. He is
        taken to what comes after that."""
        if "fight" in step:
            if self.apart:
                self.fetch()
            self.search_enemies()
        elif "go" in step and math.dist(step["at"], self.hole) < HOLE:
            self.back = self.firm
            self.next_step()
        elif "go" in step:
            self.hole = None
            self.teleport(*landing(step))

    def search_enemies(self):
        """If he walks for LOST seconds and does not hurt any of the enemies that are left, they come to him."""
        now, (_, walked, before) = time.monotonic(), self.way
        self.way = math.inf, walked + min(now - before, 0.5), now
        if walked > LOST:
            self.fetch()

    def fetch(self):
        self.apart = False
        left = [enemy for eid in self.fight if self.monsters.get(eid, 0) > 0 and (enemy := self.enemies.find(eid))]
        self.log(f"mission {self.mission}: {len(left)} enemies come to the player")
        self.way, shift = (math.inf, 0.0, time.monotonic()), self.nearer(left[0].pos) if left else ()
        for enemy in left:
            self.enemies.put(enemy, [a + b for a, b in zip(enemy.pos, shift)])

    def search_way(self, step):
        """If he walks for LOST seconds and does not get any closer, there is no way, and he is taken there."""
        now, away = time.monotonic(), math.dist(self.position, step["at"])
        closest, walked, before = self.way
        if away < closest - 2:
            self.way = away, 0.0, now
        elif walked < LOST:
            self.way = closest, walked + min(now - before, 0.5), now
        else:
            self.log(f"mission {self.mission}: no way from {self.position} to {step['at']}, the player is taken there")
            self.way = math.inf, 0.0, now
            self.teleport(*landing(step))

    def teleport(self, position, yaw=0.0):
        if self.sparrow.ridden:  # it would stay behind, and pull him back
            self.sparrow.send_away()
        self.platforms.get_off()
        self.position, self.arrived, self.settled = tuple(position), False, False
        self.brought, self.air = self.position, time.monotonic()  # if there is no ground, the client says so at once
        self.entity_call("OnTeleportIn", self.spaceno, self.space_id, list(position), yaw, 0.0, {}, eid=self.avatar_id)

    def give_weapon(self, weapon):
        """The player finds a weapon (WeaponData key) and draws it. Both are in the backpack from the start and their
        slots are there but empty: a slot is an element of a map, sent as such (PropItem oper 8)."""
        uid = f"{self.avatar['roleid']}w{(RIFLE, LAUNCHER).index(weapon) + 1}"
        slot = "energy" if weapon == LAUNCHER else "kinetic"
        if self.ammo.get(slot, [""])[0] != uid:  # he does not have it yet
            self.set_attr(self.avatar_id, ["Equip_weaponUid", slot], uid)
        self.slot, self.ammo[slot] = slot, [uid, weapon, *magazine(weapon)]
        self.show_ammo(slot)
        self.draw(slot)

    def draw(self, slot):
        """The player takes a weapon into his hands."""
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
            if table("WeaponData").get(ammo[1], {}).get("ammoType", 1) == kind and slot != strikes.HAND:
                size, reserve = magazine(ammo[1])
                if self.beginner and kind == 3:  # in the recording a brick gives 2 to 10, and he never has more than at the start
                    ammo[3] = min(ammo[3] + random.randint(*BRICK), size + reserve - ammo[2])
                else:
                    ammo[3] = min(ammo[3] + size, reserve)
                self.show_ammo(slot)
                self.perks.picked(slot)

    def show_ammo(self, slot, reloaded=False):
        """The bullets of a weapon, as the live server tells the client. Those in the magazine (bulletNumMask) come with the
        number of the last shot (<< 10): the client counts by itself and is ahead, so it leaves out older news. After a
        reload they are negative. ammoNum: those in reserve."""
        uid, _, loaded, reserve = self.ammo[slot]
        self.set_attr(self.avatar_id, ["Backpack_weaponData", uid, "bulletNumMask"], -loaded if reloaded else self.shot << 10 | loaded)
        self.set_attr(self.avatar_id, ["Backpack_weaponData", uid, "ammoNum"], reserve)

    def cs_Weapon__OnSetWeapon(self, eid, slot, *rest):
        if strikes.HAND in self.ammo:  # he still has a weapon in his hands that he has found (strikes.arm)
            slot = strikes.HAND
        self.slot = slot
        self.set_props(self.avatar_id, {"Weapon_usingSlot": slot})  # what he has in his hands again after a Super
        self.perks.swap(slot)
        if not self.beginner and slot in self.equipped:
            self.abilities.hold(self.equipped[slot][1])

    def cs_Weapon__OnReloadEnd(self, eid, slot, *rest):
        if slot in self.ammo:
            _, weapon, loaded, reserve = self.ammo[slot]
            taken = min(magazine(weapon)[0] - loaded, reserve)
            self.nine.gifts.reloaded(loaded / max(1, magazine(weapon)[0]))
            more = min(self.perks.reloaded(slot), reserve - taken)
            if taken + more > 0:
                self.feats.reloaded()
            self.ammo[slot][2:] = loaded + taken + more, reserve - taken - more
            self.show_ammo(slot, reloaded=True)

    def create_person(self, prefab_id, position, yaw=0.0, free=False, **props):
        """A character. free: it moves or shoots (gate.cs_State__GetStateDataFromClient)."""
        prefab = table("BasePrefab/NpcPrefab")[prefab_id]
        eid = self.create_in_space("Npc", {**prefab.get("Property", {}), "prefabID": prefab_id, "rotation": [0.0, yaw, 0.0], **props}, position)
        self.people.add(eid)
        if free:
            self.free.add(eid)
        return eid

    def place_zev(self, step):
        """What the Ghost does in a step."""
        if "zev" in step:
            self.zev.appear(step["zev"])
        if "leads" in step:
            self.zev.lead(zev.path(self.mission, step["leads"]))
        if "hides" in step:
            wait = step["hides"]
            self.later(wait or 0.1, self.step, self.zev.go if wait is None else self.zev.leave)

    # ---- what lies there ----
    def offer(self, key=None):
        """A thing that the player can pick up, or none any more."""
        before = self.taking
        self.taking, self.waits = None, False
        if key == RELIC_THERE:  # it lies there already. The one with the button takes its place once the client shows it
            lay = self.things.pop(key, None)
            if lay:
                asyncio.get_running_loop().call_later(SWAPS, self.remove_entity, lay)
            self.taking = self.things[key] = self.put_there(key, **strikes.usable(TAKE_RELIC, 0, None))
        elif key:
            self.taking = self.put_there(key, **strikes.usable(TAKE, 0, None))
        if before and before not in self.things.values():
            self.remove_entity(before)

    def put_there(self, key, **props):
        """A thing of the level script, or None if that has not been saved."""
        thing = zev.thing(self.mission, key)
        return thing and self.create_in_space("InteractEntity", {
            **missions.ids(missions.script(self.mission), key), "charid": thing["Property"]["charid"], **props}, thing["Property"]["position"])

    def lay(self, things):
        for key, gone in things.items():
            if gone:
                self.later(gone, self.step, functools.partial(self.take_away, key))
            elif key not in self.things:
                self.things[key] = self.put_there(key)

    def take_away(self, key):
        if there := self.things.pop(key, None):
            self.remove_entity(there)

    def cast(self, actors):
        """The enemies of a film. They wait out of sight, see nothing and cannot be hurt."""
        for eid in self.actors:
            self.remove_entity(eid)
        self.actors = {}
        for key, place in actors.items():
            thing = zev.thing(self.mission, key)
            if thing is None:
                continue
            health = combat.health(thing["PrefabID"], self.combat.scene, self.combat.level)
            eid = self.enemies.add(thing["PrefabID"], thing["Property"]["position"], 0.0, health, **missions.ids(missions.script(self.mission), key))
            enemy = self.enemies.find(eid)
            enemy.immune = enemy.led = True
            self.actors[eid] = place

    def act(self, enemies):
        """The film is over: they fight. Returns them, or nothing if they are not those of this fight."""
        actors, self.actors = self.actors, {}
        there = [eid for eid in actors if eid in self.monsters]
        if len(there) < len(enemies):
            for eid in there:
                self.remove_entity(eid)
            return []
        for eid in there:
            enemy = self.enemies.find(eid)
            enemy.immune = enemy.led = False
            self.enemies.put(enemy, actors[eid])
        return there

    def prepare(self, enemies):
        """The Walker of the next fight. The client flies its skiff well only if all the models are there: while it loads the skiff, the
        time runs already, and the Walker falls too early. So both are there before, the skiff under the ground."""
        for eid in self.waiting:
            self.remove_entity(eid)
        self.waiting = self.enter(enemies)
        whole = self.enemies.find(self.waiting[0])
        whole.immune = whole.led = True
        for one in (whole, *whole.parts):
            one.waits = True
        whole.walker.show_bar(walker.NO_BAR)
        x, y, z = whole.pos
        skiff = self.create_monster(SKIFF_MODEL, (x, y - BELOW, z), cls="MonsterShip")
        for of in (self.monsters, self.full, self.places):
            del of[skiff]
        self.ships.add(skiff)
        self.waiting.append(skiff)

    def wake(self, enemies):
        """The fight of the Walker begins, which has been prepared, unless he has come back into the game just here. Returns it."""
        if not self.waiting or self.waiting[0] not in self.monsters:
            self.prepare(enemies)
        waiting, self.waiting = self.waiting, []
        self.arrive(*waiting, time.monotonic() + walker.GIVES_UP)
        return waiting[:1]

    def arrive(self, eid, skiff, limit):
        """The skiff brings the Walker, as soon as the client has had its models for some time: before, it does not keep the direction."""
        if eid not in self.monsters:
            return
        whole, now = self.enemies.find(eid), time.monotonic()
        both = whole, *whole.parts
        since = max(one.asked for one in both)
        if now < min(since + walker.HOLDS, limit):
            if since < now:
                self.enemies.heads(eid, 0.001 * (int(now * 2) % 2))
            self.later(0.5, self.step, functools.partial(self.arrive, eid, skiff, limit))
            return
        whole.immune = whole.led = False
        for one in both:
            one.waits = False
            if one.asked < now:
                self.monster_state(self.avatar_id, one.eid)
                self.enemies.ready(one.eid)
        self.later(3 * walker.ARRIVES, self.step, functools.partial(self.remove_entity, skiff))

    def picks_up(self, eid):
        """The player has pressed the button."""
        if eid == self.taking:
            self.later(DRAWS if eid == self.things.get(RELIC_THERE) else TAKES, self.step, self.next_step)

    # ---- combat ----
    def create_monster(self, prefab_id, position, yaw=0.0, hp=100.0, camp=CAMP_FALLEN, cls="Monster", **more):
        """An enemy (MonsterPrefab). Its weapons have to be listed, or the client reports an error. It stays
        hidden until its state (State.SyncStateData) has Alive. more: other properties. A tank has turrets
        (MonsterMultiEntityData), which are entities of their own: the client puts them on it."""
        known, more = table("BasePrefab/MonsterPrefab"), {**self.shields.props(prefab_id, hp), **more}

        def looks(name):
            prefab = known[name]
            weapons = {w: {"weaponID": w, "isShow": True, "attachBone": "", "exoticResonance": {}} for w in prefab.get("weaponIDList", [])}
            return {**prefab["Property"], "prefabID": name, "hp": hp, "maxhp": hp, "level": self.combat.level, "camp": camp,
                    "rotation": [0.0, yaw, 0.0], "Weapon_weapons": weapons, "finalValue": {"maxHP": hp},  # for its health bar
                    "combatSceneId": self.combat.scene, "WeakSpot_weakSpotData": {
                        name: {"weakSpotName": name, "state": spot["initialState"]} for name, spot in combat.weak_spots(name).items()}, **more}

        names = table("MonsterMultiEntityData").get(prefab_id, {}).get("Children_PrefabID", [walker.GUN] * (prefab_id == walker.PREFAB))
        children = {base64.b64encode(gate.object_id()): name for name in names if name in known}
        eid = self.create_in_space("CompositeMonster" if children else cls, {
            **looks(prefab_id), **({"children": [child.decode() for child in children]} if children else {})}, position)
        for child, name in children.items():
            self.create_in_space("CompositeMonster", {**looks(name), "parent": eid.decode()}, position, child)
            self.parts[child] = eid, name
        self.shields.add(eid, prefab_id, hp, more)
        self.monsters[eid] = self.full[eid] = hp
        self.places[eid] = position
        return eid

    def parts_of(self, eid):
        """The turrets of an enemy: {entity id: prefab}"""
        return {part: name for part, (whole, name) in self.parts.items() if whole == eid}

    def monster_state(self, eid, who):
        if self.monsters.get(who, 1) <= 0:  # a dead one is there until it is removed: it does not get up again
            return
        self.enemies.heads(who, 0.001)
        active, data, waiting = self.enemies.states(who)
        self.entity_call("State.SyncStateData", eid.decode(), dict(
            activeStateKeys=active, activeStateParams=data, suspendStateKeys=waiting, suspendStateParams={},
            subActiveStateKeys=[], subActiveStateParams={}, subSuspendStateKeys=[], subSuspendStateParams={}), eid=who)

    def cs_SkillLite__HandleTotalSkillLiteEventFromRPC(self, eid, events, *rest):
        """What the player's skills did (SkillLiteComponent.rpcCache): [[owner, command, data], [command, data]...].
        A bullet that lands is CMD_HIT with the list of what it hit; the sword and the fist name nobody (strike).
        The bullets of the enemies are here too (combat.py). An event without an owner has that of the one before."""
        owner = None
        for *who, command, data in events:
            owner = who[0] if who else owner
            if owner != self.avatar_id.decode():
                reached = {hit[KEY_TARGET_ID].encode() for hit in hits_in(data)} if command == CMD_HIT else ()
                if self.avatar_id in reached:
                    self.combat.hit(data.get(KEY_ID))
                elif self.sparrow.eid in reached:
                    self.combat.hit(data.get(KEY_ID), self.sparrow)
                continue
            if command == CMD_START and data.get(KEY_SKILL) == FLAMES_SKILL:
                self.unfreeze()
            if command == CMD_START and data.get(KEY_SKILL) != JUMP_SKILL:
                self.abilities.cast(data.get(KEY_SKILL), data.get(KEY_ID))
            if command == CMD_EFFECT:
                self.abilities.spell(data)
            if self.beginner and command == CMD_START and data.get(KEY_SKILL) == MELEE_SKILL and self.position:
                self.strike(self.position, (0.0, 0.0, 0.0), 0.0, FIST_REACH, FIST_DAMAGE, 1)
            if self.beginner and command == CMD_EFFECT and KEY_FROM in data and KEY_DIRECTION in data:  # the flames of the sword
                self.strike(data[KEY_FROM], data[KEY_DIRECTION], SWORD_REACH, SWORD_WIDTH, SWORD_DAMAGE)
            if command == CMD_EFFECT and (data.get(KEY_BULLET) == GRENADE or combat.explodes(data.get(KEY_BULLET))):
                self.grenades.add(data.get(KEY_ID))
            if command == CMD_SKILL and KEY_SHOT in data and self.slot in self.ammo:
                self.shot = data[KEY_SHOT]
                self.perks.fire(self.slot)
                self.ammo[self.slot][2] = max(0, self.ammo[self.slot][2] - 1)
                self.show_ammo(self.slot)
                self.acts.fired()
                if self.beginner and not self.guides and self.slot == "kinetic" and self.ammo[self.slot][2] <= BULLETS[RIFLE][0] // 4:
                    self.explain(RELOAD)
            if command == CMD_HIT:
                grenade = data.get(KEY_ID) in self.grenades and data.get(KEY_BLAST) != 1
                self.traits.many = len({hit[KEY_TARGET_ID] for hit in hits_in(data)})
                self.perks.many = max(self.perks.many, self.traits.many)
                for hit in hits_in(data):
                    monster = hit[KEY_TARGET_ID].encode()
                    if self.legacy.hit(monster, self.crack(hit, grenade) if data.get(KEY_ID) not in self.abilities.spells else None):
                        pass
                    elif self.trove.hit(monster) or self.acts.hit(
                            monster, self.crack(hit, grenade) if data.get(KEY_ID) not in self.abilities.spells else None):
                        pass
                    elif self.training.hit(monster, self.crack(hit, grenade) if data.get(KEY_ID) not in self.abilities.spells else None,
                                           hit.get(KEY_HIT_POS)):
                        pass
                    elif self.beginner:  # there the sword and the fist are a strike
                        if data.get(KEY_ID) not in self.abilities.spells:
                            self.shoot(monster, hit, grenade)
                    else:
                        share = self.abilities.hit(data.get(KEY_ID), monster, hit)
                        if share:
                            self.shoot(monster, hit, grenade, share)

    def crack(self, hit, grenade):
        """What a hit of the weapon costs a thing that is as hard as an enemy."""
        uid, weapon, *_ = self.ammo.get(self.slot, (None, None))
        return lambda prefab: self.combat.strength(self.weapons.get(uid, {"weaponID": weapon}), grenade, prefab, hit)[0] if weapon else math.inf

    def shoot(self, monster, hit, grenade, share=1.0):
        if self.slot in self.ammo and (enemy := self.enemies.find(monster)):
            uid, weapon, *_ = self.ammo[self.slot]
            closed = enemy.walker.closed if enemy.walker else self.acts.closed(monster)
            mine = {"weaponID": weapon} if self.bulwark.data else self.weapons.get(uid, {"weaponID": weapon})  # there everybody is the same
            amount, weak = self.combat.strength(mine, grenade, enemy.prefab_id, hit, share, closed)
            away = math.dist(self.position, hit.get(KEY_HIT_POS) or enemy.pos)
            amount *= self.perks.stronger(monster, enemy, weak, grenade, away) * self.feats.gun(weak, grenade, away)
            amount *= self.traits.gun(monster, weapon)
            self.damage(monster, hit, amount, weak, how=weapon)
            self.perks.struck(monster, enemy, weak, grenade, away, amount)
            self.traits.struck(monster, combat.weapon(weapon)[1].get("maxExplosiveDamageMonster" if grenade else "maxHitDamageMonster", 0.0) * share)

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

    def guarded(self, monster):
        """A Servitor makes the others immune."""
        return (monster in self.fight[1:] and self.monsters.get(self.fight[0], 0) > 0 and
                "guard" in self.story[self.step])

    def damage(self, monster, hit, amount, weak=False, how=None, tower_element=None):
        """how: the id of the weapon, or the number of the skill."""
        monster = self.parts.get(monster, (monster,))[0]
        hp, enemy = self.monsters.get(monster, 0), self.enemies.find(monster)
        if hp <= 0 or enemy and enemy.immune or self.guarded(monster):
            return
        self.way = math.inf, 0.0, self.way[2]
        shown, whole = {}, amount
        if enemy:
            amount *= self.nine.gifts.stronger(monster, enemy, weak, how)
            amount = self.prey.taken(monster, enemy, amount, weak, how)
            amount = self.bulwark.taken(enemy, amount) * self.research.stronger(enemy) * self.perks.exposed(monster)
            if enemy.walker:
                amount = enemy.walker.hit(combat.spot(enemy.prefab_id, hit[combat.KEY_HIT_PART]) or "" if combat.KEY_HIT_PART in hit else None, amount)
            amount = self.acts.struck(monster, enemy, hit, amount)
            if tower_element is not None:
                amount, shown = self.shields.catch(monster, amount, how, hit, tower_element)
            elif hit:  # without one it is something that kills him in any case
                amount *= self.shields.surge(how)
                amount, shown = self.shields.catch(monster, amount, how, hit)
            whole = amount + shown.pop(shields.KEY_CAUGHT, 0.0)
            amount += shown.get(shields.KEY_BURST, 0.0)
            self.strikes.dealt(enemy, min(hp, amount))
            self.training.dealt(min(hp, amount), how, hit.get(KEY_HIT_POS))
            if not self.beginner:
                self.bounties.hit(enemy, min(hp, amount), weak, how, hp <= amount)
                if hp <= amount:
                    self.season.happened("KillMonster")
                    self.triumphs.killed(enemy, weak)
        hp = self.monsters[monster] = self.acts.hurt(monster, max(0.0, hp - amount))
        self.set_props(monster, {"hp": hp})
        info = {KEY_HIT_POS: hit.get(KEY_HIT_POS), KEY_HIT_WEAK: weak, KEY_HIT_RATIO: 1.0, KEY_SOURCE_TYPE: 1,
                KEY_ELEMENT_TYPE: 0, KEY_IS_KILLED: hp <= 0}
        burst = shown.pop(shields.KEY_BURST, 0.0)
        hints = [[monster.decode(), {**info, **shown}, whole]] + [[monster.decode(), {**info, **shown, shields.KEY_BURST: True}, burst]] * bool(burst)
        if whole:
            self.entity_call("Behavior.ShowDamageHintList", hints, eid=self.avatar_id)
        while monster in self.fight[:1] and self.to_come and 0 < hp < self.to_come[0][0] * self.full[monster]:
            _, others, *place = self.to_come[0]
            self.reinforce(others)  # if a table fails here the wave is still to come: the next hit tries again
            self.to_come.pop(0)
            if place:
                boss = self.enemies.find(monster)
                boss.post = list(place[0])
                self.enemies.walk(boss, [boss.post], enemies.RUN)
        if hp <= 0:
            if not self.beginner and enemy:
                self.more_ammo(1)
                self.strikes.kills += 1
                self.nine.gifts.killed(monster, enemy, weak, how)
                self.perks.killed(monster, enemy, weak, how)
                self.feats.killed(enemy, how)
                self.traits.killed(monster, how)
                self.emanare.killed()
                self.prey.killed(enemy, weak, how)
                self.legacy.killed(enemy)
                self.mutated.killed(enemy, how)
                self.bulwark.killed(enemy)
                self.leviathan.killed(enemy)
                self.trove.killed(enemy)
                self.race.killed()
                self.rewards.leave(enemy.prefab_id, self.places[monster])
            if self.beginner and enemy:
                self.drop_ammo(monster, enemy)
            if enemy and enemy.bursts:
                self.combat.burst(enemy)
            else:
                if enemy and enemy.walker:
                    enemy.walker.dies()
                # DieActionInfoKey: without type, dir, zone and elementType DeadState.NormalDead fails
                for one in (*self.parts_of(monster), monster):
                    self.entity_call("State.Handle", STATE_DIE, {"fromEntityID": self.avatar_id.decode(), "type": 0, "dir": 0,
                                                                 "zone": "", "elementType": 0}, eid=one)
                asyncio.get_running_loop().call_later(walker.LIES if enemy and enemy.walker else 6, self.remove_entity, monster)
                self.beaten(monster)
        if enemy:
            self.nine.gifts.struck(monster, amount, weak, how)
            self.prey.struck(monster, amount, how)

    def drop_ammo(self, monster, enemy):
        """In the first mission the enemies leave grenades from when the player has something to shoot them with. The very first one does in
        any case: the hint is there (POWER_AMMO)."""
        if any(weapon == LAUNCHER for _, weapon, *_ in self.ammo.values()):
            if self.story[self.step].get("gun") == LAUNCHER and monster in self.fight[:1]:
                self.rewards.lay(rewards.HEAVY_AMMO, self.places[monster])
            else:
                tier = combat.table("BasePrefab/MonsterPrefab").get(enemy.prefab_id, {}).get("numericTier", 1)
                self.rewards.leave_ammo("Normal" if tier == 1 else "Elite", self.places[monster])

    def beaten(self, monster):
        """An enemy is dead: by the player, or because it has blown itself up. With the last one the fight is over."""
        self.acts.gone(monster)
        step = self.story[self.step] if 0 <= self.step < len(self.story) else {}
        if "victory" in step and (enemy := self.enemies.find(monster)) and enemy.walker:
            self.play_music(step["victory"])
        left = self.fight + (self.helpers if self.beginner else [])  # those that came to help the Walker have to die, too
        if "fight" in step and monster in left and not any(self.monsters.get(m, 0) > 0 for m in left):
            if "ends" in step:
                self.shout(step["ends"])
            self.later(step.get("rest", PAUSE), self.step, self.held)

    def remove_entity(self, eid):
        """An entity of the place leaves it."""
        self.ships.discard(eid)
        for part in self.parts_of(eid):
            del self.parts[part]
            self.remove_entity(part)
        guid = self.guids.pop(eid, None)
        self.in_space.pop(eid, None)
        self.monsters.pop(eid, None)
        self.full.pop(eid, None)
        self.places.pop(eid, None)
        self.shields.remove(eid)
        self.people.discard(eid)
        self.free.discard(eid)
        if guid:
            self.call("update_aoi_guid", gate.pb_field(1, self.guids[self.avatar_id]) + gate.pb_field(5, guid))

    # ---- experiments ----
    def console(self, kind, args):
        """A line of DRGATE_CONSOLE (see cs_System__ClientKeepAlive)."""
        if kind == "monster":
            self.log(f"console: monster {self.enemies.add(*args).decode()}")
        elif kind == "kill":  # the enemies of this step
            for monster in self.fight + self.helpers:
                self.damage(monster, {}, 1e9)
        elif kind == "hurt":  # by so much, and which of them
            amount, number = (*args, 0)[:2]
            self.damage(self.fight[number], {}, amount)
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
        elif kind == "sign":  # ChatImagesData or a picture of the client, seconds
            self.sights.sign(*args)
        elif kind == "words":  # NarrativeKeywordData
            self.sights.words(dict.fromkeys(args, 0))
        elif kind == "tip":  # a text in the bubble of Zev, or "" for none
            self.sights.tip(*args)
        elif kind == "effect":  # its key in the level script, and how many metres before him to the north: does the client show it at all?
            key, north = args
            x, y, z = self.position
            self.create_in_space("SceneEffect", {**missions.ids(missions.script(self.mission), key), "translation": [x, y, z + north],
                                                 "createTime": time.time()}, [x, y, z + north])
        elif kind == "tell":  # "zev" or "enemy", a method and its arguments
            who, *what = args
            self.entity_call(*what, eid=self.zev.eid if who == "zev" else self.fight[0])
        elif kind == "state":  # StateCmdType and its arguments, for the first enemy of this step
            self.entity_call("State.HandleFromRPC", *args, eid=self.fight[0])
        elif kind == "zev":
            self.zev.appear(args)
        elif kind == "teleport":  # position, yaw
            self.teleport(*args)
        elif kind == "travel":  # map, position, yaw: the same with the loading screen, for places farther away
            self.enter_space(*args)
        elif kind == "dungeon":  # DungeonData key
            self.enter_dungeon(*args)
        elif kind == "quest":  # the client loads the script of this quest, for tools/livetable.py
            self.quests.load(*args)
        else:
            raise ValueError(kind)
