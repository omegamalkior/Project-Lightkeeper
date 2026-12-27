"""The Training Ground (space 9982, docs/training.md): the player chooses enemies at a console, as those of any activity, and shoots at them. A
display on the left says what damage he does. There are ammunition, chairs, and targets that never break.

What stands there is in the level script TrainingGround. What one can do with it, where the enemies appear, how strong they are and
how the damage is counted is from a recording. The live server lets in only who is in a clan with a certain building; ours lets in everybody."""
import math
import time

import combat
import gate
import haven
import prologue
import strikes

SPACE, SCRIPT, ENTITY = 9982, "TrainingGround", "WorldGuildRangeDataEntity"
SPAWN = (-57.0, -11.0, -124.0), 0.0
ENTER, CHOOSE, AMMO = 145, 133, 144  # InteractData
PANEL = "ClanMonsterMainUIProxy"
OWN = 1001  # avatar2level: a copy of the place that belongs to one player. While he has one, the display counts for him
SPOTS = (-25.5, -10.8, -67.2), (-20.7, -10.8, -69.8), (-26.5, -10.8, -55.9), (-27.7, -10.8, -61.6), (-15.1, -10.8, -69.5)
NO_LIST = 1  # PropItem.oper: a list without anything
RANKS = 2107, 2011, 2108, 2125, 2109  # the statues of the best players of a clan: nobody
STATUES = {"木桩": [2107], "木桩1": [2108], "木桩2": [2109], "木桩3": [2125], "木桩4": [2021, 2022]}  # which rank each one shows (rankList)
KINDS = {"SceneEffect", "SceneModelEffect", "InteractDressEntity", "SupplyPoint", "InteractEntity", "TrackBall", "GuildRangeSpiling",
         "GuildRangeChargeSpiling"}
UNUSED = "传送台"  # a platform that leads somewhere: not there in the recording
TARGET = {"maxhp": 1682500.0, "hp": 1682500.0, "charid": "s4407", "camp": 3, "sunshinePrefabID": "hongsejiemifeiji", "rank": "Normal",
          "materialIDOnCreate": "sm70182", "mechanicsTemplate": "UnlimitedHP_Destructible", "shapeType": 1, "shapeArgs": [0.6, 0.6, 0.6],
          "shapeOffset": [0.0, 0.0, 0.0], "MovingEnt_curRot": [0.0, 90.0, 0.0], "MovingEnt_speed": 0.0, "featureType": 1}
SOFT = "Common_Fallen_Dreg_Pistol_Normal"  # such a target takes as much as one of these; ours
ENOUGH = 30.0  # so long after the last hit a count is over
EMPTY = {name: 0.0 for name in ("lastDamage", "totalDamage", "weaponDamage", "baseSkillDamage", "superBilityDamage", "lastDamTime", "startTime",
                                "finishTime", "stopStartTime", "stopEndTime", "lastDis", "dps")}
GONE = "TID_Clan_PY_ShootingRange_Reset_Level"


def scripts():
    """For DRGATE_LEVELS (enemies.py)."""
    return [SCRIPT]


class Training:
    """The visit of a session's player."""
    def __init__(self, session):
        self.session = session
        self.leave()

    def leave(self):
        self.data, self.scene, self.fell = None, None, False
        self.balls, self.supplies = {}, set()  # targets that never break -> their health; where there is ammunition
        self.count, self.counts = None, 0  # what he has done since the first hit, and how many counts there were
        self.chosen = {}  # the enemies that he wanted: {activity: {spot: kind}}

    def enter(self):
        self.session.enter_space(SPACE, *SPAWN, {"exitSpaceNo": haven.HAVEN})

    def arrive(self):
        self.leave()
        if self.session.spaceno != SPACE:
            return
        self.data = self.session.create_in_space(ENTITY, {
            "createTime": time.time(), "gameTime": -1.0, "avatar2level": {}, "damStatistics": {},
            "roleData": {rank: {"ownerID": "", "ownerUID": 0, "roleData": "", "score": 0.0} for rank in RANKS}}, self.session.position)
        try:
            level = strikes.level(SCRIPT)
        except OSError:
            self.session.log(f"training: the level script {SCRIPT} is missing in runtime/levels (tools/gamedata.py makes it)")
            return
        for key, thing in level.things.items():
            if thing["Type"] in KINDS and UNUSED not in thing["Edit"]["editName"]:
                self.create(level, key, thing)

    def create(self, level, key, thing):
        name, cls = thing["Edit"]["editName"], thing["Type"]
        props = {"belongEtsName": level.script, "instanceID": key, "entityKey": key, "createTime": time.time(), "rotation": list(level.turn(thing))}
        if cls == "SupplyPoint":
            props.update(haven.usable(AMMO), GuideUI_style=6, GuideUI_visible=1, GuideUI_showDistance=10, GuideUI_template="ZhongXingZiTan",
                         skillRecover=0)
        elif cls == "InteractEntity":
            props.update(haven.usable(CHOOSE, PANEL), GuideUI_offset=[0.0, 2.2, 0.0], GuideUI_visible=1, GuideUI_showDistance=20)
        elif cls == "TrackBall":
            props.update(TARGET)
        elif cls == "GuildRangeSpiling":
            props.update(rankList=STATUES.get(name, []), scale=1.5, Interact_num=-1)
        elif cls == "GuildRangeChargeSpiling":
            props.update(Interact_num=-1)
        elif cls == haven.SEAT:
            props.update(haven.usable(haven.SIT), dressID=haven.SEATED, currentUseAvatarID="")
        eid = self.session.create_in_space(cls, props, level.place(thing))
        if cls == "SupplyPoint":
            self.supplies.add(eid)
        elif cls == "TrackBall":
            self.balls[eid] = TARGET["hp"]
        elif cls == haven.SEAT:
            self.session.haven.used[eid] = thing["Property"]

    def use(self, eid, choice):
        """The player does something with a thing, or has asked Bazinet to let him in."""
        if choice == ENTER:
            self.enter()
        elif eid in self.supplies:
            for slot, ammo in self.session.ammo.items():
                if combat.table("WeaponData").get(ammo[1], {}).get("ammoType", 1) == 3:
                    more = prologue.magazine(ammo[1])[1] - ammo[3]
                    ammo[3] += more
                    self.session.show_ammo(slot)
                    self.session.entity_call("Weapon.OnAmmoAdd", ammo[1], more, 2, eid=self.session.avatar_id)

    # ---- the enemies ----
    def choose(self, sets):
        """The enemies that he wants, instead of those that are there. sets: {activity: {spot: kind}}. They are as strong as in that activity
        (combatSceneId)."""
        session = self.session
        if not self.data:
            return
        kinds, rules = combat.table("BasePrefab/MonsterPrefab"), combat.table("ActivityRuleData")
        self.clear()
        if self.chosen:
            session.entity_call("ShowTips", GONE, {"name": session.avatar.get("name", "")}, eid=session.avatar_id)
        self.chosen = sets
        session.set_props(session.avatar_id, {"aoiLevels": [10, OWN]})
        session.entity_call("EnterMonsterAoiLevel", 0, eid=session.avatar_id)
        session.set_attr(self.data, ["avatar2level", session.avatar_id.decode()], OWN, gate.PROP_AMAP)
        for activity, spots in sets.items():
            self.scene = rules.get(str(activity), {}).get("combatSceneId") or "default"
            for spot, kind in spots.items():
                if kind in kinds and 0 <= int(spot) < len(SPOTS):
                    at = SPOTS[int(spot)]
                    to = session.position or SPAWN[0]
                    session.enemies.come("training", [kind], at, math.atan2(to[0] - at[0], to[2] - at[2]), None, {})
        session.log(f"training: {sum(map(len, sets.values()))} enemies of {', '.join(map(str, sets))}")

    def back(self):
        """No enemies any more: he is among the others again."""
        self.clear()
        if self.chosen:
            self.chosen = {}
            self.session.set_props(self.session.avatar_id, {"aoiLevels": [0, 10]})
            self.session.set_attr(self.data, ["avatar2level", self.session.avatar_id.decode()], None, gate.PROP_AMAP)

    def clear(self):
        for group in [group for group in self.session.enemies.groups if group.name == "training"]:
            for enemy in group.members:
                self.session.monsters.pop(enemy.eid, None)
            self.session.enemies.remove(group)
            self.session.enemies.groups.remove(group)

    @property
    def level(self):
        """Of the enemies: that of the activity, or as high as it goes. In the recording the player had the highest one."""
        scene = combat.table("CombatSceneData").get(self.scene, {})
        return scene.get("maxMonsterLevel") if scene.get("dynamicLevel", True) else scene["level"][0]

    def tick(self, now):
        if not self.data:
            return
        if self.fell and not self.session.combat.dead and self.chosen:  # after a death they are gone, and he is back among the others
            self.back()
        self.fell = self.session.combat.dead
        if self.count and self.count["startTime"] and time.time() > self.count["lastDamTime"] + ENOUGH:
            self.tell(finishTime=time.time(), dps=self.count["totalDamage"] / (time.time() - self.count["startTime"]))
            self.another()

    # ---- the count ----
    def another(self):
        """A new one, with nothing in it yet."""
        self.count, self.counts = dict(EMPTY), self.counts + 1
        self.session.set_attr(self.data, ["damStatistics", self.session.avatar_id.decode(), 0], self.count, gate.LIST_APPEND + 4)

    def tell(self, **props):
        self.count.update(props)
        for name, value in props.items():
            self.session.set_attr(self.data, ["damStatistics", self.session.avatar_id.decode(), self.counts - 1, name], value)

    def dealt(self, amount, how, place):
        """Damage that he has done. how: the id of the weapon, or the number of the skill."""
        if not self.data or amount <= 0:
            return
        session, now = self.session, time.time()
        if not self.count:
            session.set_attr(self.data, ["damStatistics", session.avatar_id.decode()], [], NO_LIST)
            self.another()
        if not self.count["startTime"]:
            self.tell(lastDamTime=now, startTime=now)
        by = "weaponDamage"
        if isinstance(how, int):
            by = "superBilityDamage" if session.abilities.place(how) == "superAbility" else "baseSkillDamage"
        away = math.dist(place, session.position) if place and session.position else self.count["lastDis"]
        self.tell(lastDamTime=now, lastDamage=amount, totalDamage=self.count["totalDamage"] + amount, lastDis=away, **{by: self.count[by] + amount})

    def hit(self, eid, damage, place):
        """Whether he has hit one of the targets that never break. damage: a function, or None for an ability."""
        if eid not in self.balls:
            return False
        amount = damage(SOFT) if damage else 0.0
        if 0 < amount < math.inf:
            self.balls[eid] = self.balls[eid] - amount if self.balls[eid] > amount else TARGET["hp"]
            self.session.set_props(eid, {"hp": self.balls[eid]})
            self.session.entity_call("Behavior.ShowDamageHintList", [[eid.decode(), {
                prologue.KEY_HIT_POS: place, prologue.KEY_HIT_WEAK: False, prologue.KEY_HIT_RATIO: 1.0, prologue.KEY_SOURCE_TYPE: 1,
                prologue.KEY_ELEMENT_TYPE: 0, prologue.KEY_IS_KILLED: False}, amount]], eid=self.session.avatar_id)
            self.dealt(amount, "", place)
        return True


class Handlers:
    """The client's calls about it, for GateSession."""
    def cs_Guild__ReqEnterGuildRange(self, eid, *rest):
        self.training.enter()

    def choose_targets(self, eid, sets, *rest):
        """What he has chosen at the console, and CONFIRM."""
        self.training.choose(sets)

    def cs_RequestLeaveAoiLevel(self, eid, *rest):
        """The button at the top, and CONFIRM."""
        self.training.back()

    def cs_RequestClearMonster(self, eid, *rest):
        self.training.clear()

    def cs_RequestResetMonster(self, eid, *rest):
        self.training.choose(self.training.chosen)


# We have no name for the first one. The names of the others are only in runtime/rpc_names.json if the client had the page loaded
for number, handler in ((1265259860, Handlers.choose_targets), (634729917, Handlers.cs_RequestLeaveAoiLevel),
                        (1667949976, Handlers.cs_RequestClearMonster), (1028432285, Handlers.cs_RequestResetMonster)):
    setattr(Handlers, f"cs_#{number}", handler)
