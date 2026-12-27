"""Rooms of the Realm of the Nine in which the player captures something, instead of killing everybody (docs/nine.md).

Their level script has an OccupyPointPVE or several. With one of them the capture stops at half (UConst.OccupyStatus 2) until the elites who come
then are dead. Several are captured one after another. The enemies come when he has captured so much of it. For the three rooms of the third tower
of Order that is from a recording; for the others we go by the names of the groups, which begin with the number of their phase or place."""
import math
import re
import time

import gate
import missions

POINT = "OccupyPointPVE"
FREE, HOLDING, STOPPED, TAKEN = 0, 1, 2, 4  # UConst.OccupyStatus
READY, RED, BLUE = 2, 536870914, 268435458  # Status_state: as it is at first, while the capture is stopped, and when it goes on
ONE, MORE = 1.6, 4.0  # percent in a second, for a place alone (recorded: 1.5 and 1.7), and for each of several
SPEED = {500405: 1.5, 500438: 1.7}
HALF = 50.0
NEXT, STOP, ON = "dc01004", "dc01016", "dc01015"  # messages: "Proceed to the next zone", "Defeat the elite combatant", "Continue to capture"
# What to do, on the left of the screen: "Capture the zone", "Capture 3 zones", "Defeat the elite combatants"
CAPTURE, SEVERAL = "TID_ReusableTerms_7R", "TID_ReusableTerms_mk"
DEFEAT = "TID_ETS_500405_03F_L_FA_NOD.aKuMC6BtrkwKzyZhdScxFP.Data.bbList.0.nodeDesc"
TITLE, BROKEN = "TID_DungeonCrawl_Basic_PY_LevelInfoPart2", "ZH_STR(, TID_ReusableTerms_hq)"  # "3/10: Elite Stage", "Capture interrupted"
PAUSE = 0.6  # seconds between two of a group
ELITES = re.compile("_(Elite|Head|Boss)$")
AFTER = {"外侧": 28.0, "补充": 40.0}  # these groups of a phase come later than the others; ours, near what is recorded
# room -> for each phase or place: (percent, group, kind, how many)
SEEN = {
    500405: (
        ((2, "1阶段1 L shank", "Fallen_Shank_Pistol_Normal", 3), (2, "1阶段1 R shank", "Fallen_Shank_Pistol_Normal", 3),
         (6, "1-魔眼L", "Fallen_Vandal_Rifle_Elite", 1), (6, "1-魔眼R", "Fallen_Vandal_Rifle_Elite", 1),
         (25, "1阶段1 L shank", "Fallen_Shank_Pistol_Normal", 3), (25, "1阶段1 R shank", "Fallen_Shank_Pistol_Normal", 3)),
        ((50, "2-M 重飞机", "Fallen_HeavyShank_Turret_Elite", 1), (50, "2-M 重飞机1", "Fallen_HeavyShank_Turret_Elite", 1),
         (50, "2-L自爆", "Fallen_Shank_Exploder_Normal", 3), (50, "2-R自爆", "Fallen_Shank_Exploder_Normal", 3)),
        ((58, "3阶段 L shank", "Fallen_Shank_Pistol_Normal", 3), (58, "3阶段 R shank", "Fallen_Shank_Pistol_Normal", 3),
         (60, "3-L 狙", "Fallen_Vandal_Rifle_Elite", 1), (60, "3-R 狙", "Fallen_Vandal_Rifle_Elite", 1),
         (66, "3-魔眼", "Fallen_Vandal_Rifle_Elite", 1),
         (78, "3阶段 L shank", "Fallen_Shank_Pistol_Normal", 3), (78, "3阶段 R shank", "Fallen_Shank_Pistol_Normal", 2))),
    500438: (
        ((2, "1-士兵R-L", "Hive_Acolyte_Shredder_Normal", 3), (2, "1-骑士r", "Hive_Knight_Boomer_Elite", 1),
         (2, "1-骑士l", "Hive_Knight_Boomer_Elite", 1), (7, "1-士兵L-R", "Hive_Acolyte_Shredder_Normal", 3),
         (30, "1- 士兵R外侧", "Hive_Acolyte_Shredder_Normal", 3)),
        ((50, "2- 士兵L外侧", "Hive_Acolyte_Shredder_Normal", 3), (50, "2- 士兵R外侧", "Hive_Acolyte_Shredder_Normal", 3),
         (50, "2-女巫L", "Hive_Wizard_Default_Elite", 1), (50, "2-女巫R", "Hive_Wizard_Default_Elite", 1)),
        ((51, "3-奴仆l", "Hive_Thrall_Default_Normal", 3), (54, "3-奴仆r", "Hive_Thrall_Default_Normal", 3),
         (54, "3-骑士l", "Hive_Knight_Boomer_Elite", 1), (58, "3-骑士r", "Hive_Knight_Boomer_Elite", 1),
         (62, "3-欧哥M", "Hive_Ogre_Default_Elite", 1), (75, "3- 士兵L外侧", "Hive_Acolyte_Shredder_Normal", 3))),
    500508: (
        ((3, "1-Shank L", "Fallen_Shank_Pistol_Normal", 1), (3, "1-Shank R", "Fallen_Shank_Pistol_Normal", 1),
         (7, "1-Vandal L", "Fallen_Vandal_Rifle_Normal", 2), (7, "1-Vandal R", "Fallen_Vandal_Rifle_Normal", 2),
         (55, "1-Shank狙L", "Fallen_Shank_Sniper_Elite", 1), (55, "1-Shank狙R", "Fallen_Shank_Sniper_Elite", 1),
         (55, "1-Shank L补充", "Fallen_Shank_Pistol_Normal", 2), (55, "1-Shank R补充", "Fallen_Shank_Pistol_Normal", 1),
         (85, "1-Shank R补充", "Fallen_Shank_Pistol_Normal", 1)),
        ((1, "2-Shank L", "Fallen_Shank_Pistol_Normal", 1), (1, "2-Shank R", "Fallen_Shank_Pistol_Normal", 1),
         (1, "2-Shank狙L", "Fallen_Shank_Sniper_Elite", 1), (1, "2-Shank狙R", "Fallen_Shank_Sniper_Elite", 1),
         (25, "2-Vandal R", "Fallen_Vandal_Rifle_Normal", 3)),
        ((1, "3-Shank狙L", "Fallen_Shank_Sniper_Elite", 1), (1, "3-Shank狙R", "Fallen_Shank_Sniper_Elite", 1),
         (1, "3-Shank L", "Fallen_Shank_Pistol_Normal", 2), (1, "3-Shank R", "Fallen_Shank_Pistol_Normal", 1),
         (25, "3-Vandal L", "Fallen_Vandal_Rifle_Normal", 3), (45, "3-Shank L", "Fallen_Shank_Pistol_Normal", 2),
         (45, "2-Shank R", "Fallen_Shank_Pistol_Normal", 1), (45, "H-HeavyShank ", "Fallen_HeavyShank_Turret_Head", 1))),
}


def name(thing):
    return thing["Edit"].get("editName") or ""


def points(room):
    """The places to capture, in their order: [key]."""
    things = missions.script(room)
    found = [key for key, thing in things.items() if thing["Type"] == POINT]
    return sorted(found, key=lambda key: re.sub(r"\D", "", name(things[key])))


def phases(room, cast, wave):
    """Who comes when: for each phase of the only place, or for each place, [(percent, kind, spot, direction)]. cast: {group: kinds}, wave: the
    number that a name begins with (nine.py). They are only asked for a room that nobody has recorded."""
    things, count = missions.script(room), len(points(room))
    by = {name(thing): key for key, thing in things.items() if thing["Type"] == "BatchSpawn"}

    def stand(key, kinds):
        return missions.stand(kinds, missions.place(things[key]), missions.turn(things, things[key]))
    if room in SEEN:
        return [[(percent, *one) for percent, group, kind, number in phase for one in stand(by[group], ["Common_" + kind] * number)]
                for phase in SEEN[room]]
    parts = 3 if count == 1 else count
    found = [[] for _ in range(parts)]
    numbers = sorted({wave(name(things[key])) for key in cast()})
    for key, kinds in cast().items():
        part = min(parts - 1, numbers.index(wave(name(things[key]))) * parts // max(parts, len(numbers)))
        begins = part * HALF if count == 1 and part < 2 else HALF + 1 if count == 1 else 1.0
        late = next((more for sign, more in AFTER.items() if sign in name(things[key])), 5.0 if ELITES.search(kinds[0]) else 1.0) if kinds else 0.0
        found[part] += [(begins if count == 1 and part == 1 else begins + late, *one) for one in stand(key, kinds)]
    return [sorted(phase, key=lambda one: one[0]) for phase in found]


class Zone:
    """What is captured in the room where the player is."""
    def __init__(self, nine, room, waves):
        self.nine, self.session, self.room = nine, nine.session, room
        self.keys, self.left = points(room), waves  # left: who is still to come
        self.speed = SPEED.get(room, ONE if len(self.keys) == 1 else MORE)
        self.at, self.eid, self.status = -1, None, FREE  # which of them it is, its entity, and what he does
        self.points, self.since = {}, 0.0  # key -> entity; when he has got `held`
        self.held, self.stops, self.elites = 0.0, set(), []
        self.listed = False  # whether the client knows him as one of those who capture it
        self.next, self.node = 0.0, None  # when somebody may come again; the line that says what to do
        for key in self.keys[:1]:
            self.lay(key)
        self.go_on()
        self.show(CAPTURE if len(self.keys) == 1 else SEVERAL, len(self.keys))

    def show(self, text, number, prompt=""):
        """What to do now."""
        self.done()
        self.node, self.number = f"zone{len(self.stops)}{self.status}", number
        self.session.set_attr(self.session.avatar_id, ["Task_taskUIControlNodes", self.node], {
            "nodeID": self.node, "result": 0, "finishList": [0], "bbValueList": [0], "hideList": [], "showLoopTask": 0, "startDataJs": {
                "taskID": "DungeonCrawl", "taskType": 11, "st": time.time(), "nodeTitle": TITLE, "etsName": "", "useCAData": 0,
                "nodeTitleArgs": {"num_0": str(self.nine.level), "num_1": str(len(self.nine.rooms))}, "timeLimit": 0.0, "showTimeLimit": 1,
                "groupType": 0, "groupNum": 1, "taskUIStyleID": -1, "titleRightContent": "", "titleRightIcon": "guide_triangletile",
                "showTitleRightNode": 0, "bbList": [{
                    "nodeDesc": f"ZH_STR(, {text})", "value": number, "itemStatusType": 0, "itemCompleteStatusType": -1, "isOptionalTask": 0,
                    "optionalTimeLimit": -1, "isLoopTask": 0, "style1_type": 3, "style1_visible": 1, "style1_textureKey": "guide_occupy_task",
                    "style2_type": 0, "style2_graduation": -1, "style3_type": 1 if prompt else 0, "style3_promptText": prompt,
                    "beginTextureKey": "", "newNodeDesc": "", "completeNodeDesc": ""}]}}, gate.PROP_AMAP)

    def count(self, number):
        """So many are done."""
        for name, value in (("bbValueList", [float(number)]), ("finishList", [int(number >= self.number)])):
            self.session.set_attr(self.session.avatar_id, ["Task_taskUIControlNodes", self.node, name], value)

    def done(self):
        if self.node:
            self.count(self.number)
            self.session.set_attr(self.session.avatar_id, ["Task_taskUIControlNodes", self.node, "result"], 1)
            self.session.set_attr(self.session.avatar_id, ["Task_taskUIControlNodes", self.node], None)
            self.node = None

    def lay(self, key):
        """A place, with its mark on the screen."""
        things = missions.script(self.room)
        self.points[key] = self.session.create_in_space(POINT, {
            **missions.ids(things, key), "Status_state": READY, "unitType": 3, "materialIDOnDestroy": "sm70094", "Interact_num": 1,
            "Interact_cfgs": [], "prefabShaderDataList": [], "CProgress_refreshTime": time.time(), "GuideUI_template": "Occupation",
            "GuideUI_avatars": [self.session.avatar_id.decode()], "GuideUI_offset": [0, 1.0, 0], "GuideUI_style": -1, "GuideUI_visible": 1,
            "GuideUI_stamp": time.time()}, missions.place(things[key]))

    def go_on(self):
        """The next place. All of them are there after the first one."""
        self.at += 1
        for key in self.keys[1:] if self.at else ():
            if key not in self.points:
                self.lay(key)
        self.eid, self.held, self.status, self.stops = self.points[self.keys[self.at]], 0.0, FREE, set()

    def tell(self, **props):
        self.session.set_props(self.eid, props)

    def notify(self, message):
        self.session.entity_call("ScreenNotify", message, eid=self.session.avatar_id)

    @property
    def inside(self):
        """Whether he stands in it."""
        thing, position = missions.script(self.room)[self.keys[self.at]], self.session.position
        x, y, z = missions.place(thing)
        return bool(position) and not self.session.combat.dead and abs(position[1] - y) < 5.0 and math.hypot(
            position[0] - x, position[2] - z) < (thing["Property"].get("effectRadius") or 5.0)

    def among(self, inside):
        if inside and not self.listed:
            self.session.list_append(self.eid, "entityIDList", self.session.avatar_id.decode())
        elif self.listed and not inside:
            self.session.list_pop(self.eid, "entityIDList", 0)
        self.listed = inside

    def tick(self, now):
        """Ten times a second. True: all is captured."""
        if self.status == HOLDING:
            self.held = min(100.0, self.held + self.speed * (now - self.since))
        self.since = now
        self.come(now)
        if self.status == STOPPED:
            if not any(enemy in self.elites for enemy in self.session.enemies.alive()) and not self.due(HALF):
                self.status = FREE
                self.tell(Status_state=BLUE)
                self.notify(ON)
                self.show(CAPTURE, 1)
            return False
        if len(self.keys) == 1 and self.held >= HALF and not self.stops:
            self.stops.add(HALF)
            self.status = STOPPED
            self.tell(Status_state=RED, statusCode=STOPPED, CProgress_rate=0.0, CProgress_point=self.held)
            self.notify(STOP)
            self.show(DEFEAT, len(self.elites) + sum(bool(ELITES.search(one[1])) for _, one in self.due(HALF)), BROKEN)
            return False
        if self.held >= 100.0:
            for props in ({"CProgress_point": 100.0}, {"CProgress_rate": 0.0}, {"statusCode": TAKEN}, {"Status_enabled": 0, "GuideUI_visible": 0}):
                self.tell(**props)
            self.among(False)
            if self.at + 1 >= len(self.keys):
                self.done()
                return True
            self.count(self.at + 1)
            self.notify(NEXT)
            self.go_on()
            return False
        inside = self.inside
        if inside != (self.status == HOLDING):  # what he has does not get less when he leaves; that is ours
            self.status = HOLDING if inside else FREE
            self.among(inside)  # in this order: the client shows how far he is when the status says that he is among those
            for props in ({"CProgress_refreshTime": time.time(), "CProgress_point": self.held}, {"CProgress_rate": self.speed if inside else 0.0},
                          {"statusCode": self.status, "GuideUI_visible": 0 if inside else 1}):
                self.tell(**props)
        return False

    def due(self, percent):
        """Those who should be there with so much."""
        alone = len(self.keys) == 1
        return [(phase, one) for number, phase in enumerate(self.left) for one in phase
                if (alone or number == self.at) and one[0] <= percent and (not alone or number < 2 or self.status != STOPPED)]

    def come(self, now):
        """One of each group at a time."""
        if now < self.next or not self.session.settled:
            return
        came = set()
        for phase, one in self.due(max(self.held, HALF if self.status == STOPPED else 0.0)):
            _, kind, spot, turn = one
            where = round(spot[0] / 4), round(spot[2] / 4)
            if where in came:
                continue
            came.add(where)
            phase.remove(one)
            enemy = self.session.enemies.come("zone", [kind], spot, math.radians(turn), None, {}).members[0]
            if len(self.keys) == 1 and phase is self.left[1] and ELITES.search(kind):
                self.elites.append(enemy)
        self.next = now + PAUSE
