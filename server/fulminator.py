"""The strike "Fulminator" (dungeon 300205 and its harder forms): the Fallen have a machine that makes storms, and Vanok runs it.
Read off a video like rescue.py (docs/missions.md). The way in, the result and the chest are strikes.py's."""
import courses
from courses import GONE

# Texts by their number, as in rescue.py
ALARM, APPROACH, SNEAK, HUNT, DIVE, UP, RECAPTURE = (  # the titles
    "3600283640", "3954291797", "2797521561", "3853155374", "3958513953", "3564175160", "4161957669")
CENTER, GUARDS, HALL, EXPLORE, STOP, BACKDOOR, CAPTURE = (
    "900390451", "1016935764", "2548262679", "4097912527", "3506853869", "965474255", "3461959028")
MACHINE, TUNNEL, POWER, ACTIVATE, ELEVATOR, VANOK, CORES = (
    "1450257225", "3317601817", "1910830670", "192474804", "845185830", "1851793230", "3432192078")
DREG, ELITE, SHANK, HEAVY, EXPLODER, WRETCH, MARAUDER, MARKSMAN, SERVITOR = (
    "Common_Fallen_Dreg_Pistol_Normal", "Common_Fallen_Dreg_Pistol_Elite", "Common_Fallen_Shank_Pistol_Normal", "Common_Fallen_Shank_Pistol_Elite",
    "Common_Fallen_Shank_Exploder_Normal", "Common_Fallen_Wretch_Spear_Normal", "Common_Fallen_Marauder_Blade_Normal",
    "Common_Fallen_Vandal_WireRifle_Normal", "Common_Fallen_Servitor_Default_Elite")
CAPTURED = 55  # seconds until the control room was theirs, all three of them
SHIELD = 0.55  # so much of the bar of Vanok was left when his Servitors came
DRAWS = "boss吸取电流_L", "boss吸取电流_R", "boss吸取电流_补充L", "boss吸取电流_补充R"  # the current that Vanok draws out of the towers


def story(dungeon):
    """For missions.plan."""
    c = courses.Script(dungeon, ALARM)
    if not c.things:
        return []

    def around(*groups):
        return [enemy for group in groups for enemy in c.group(*(group if isinstance(group, tuple) else (group,)))]

    def back(number):
        return f"阶段复活点{number}"
    way_in = [c.way(CENTER, back(2), 12, back(1))]
    c.title = APPROACH
    way_in += [c.fight(GUARDS, "巡逻dreg1", "巡逻dreg2", "巡逻shank1", "巡逻shank2", "巡逻shank3", back=c.back(back(2)))]
    c.title = SNEAK
    hall = [
        c.way(HALL, "大厅入口雷达", 9, back(3)),
        c.fight(GUARDS, ("B1_初始", SHANK, SHANK), ("B1_杂兵L", DREG, WRETCH), ("B1_杂兵R", DREG, WRETCH), ("B1_飞机L", SHANK, SHANK),
                ("B1_飞机R", SHANK, SHANK), back=c.back(back(3))),
        c.fight(GUARDS, ("B1_飞机R1", HEAVY), ("B1_冲脸R", MARAUDER, DREG, DREG), ("B1_杂兵L", DREG, DREG), back=c.back(back(3))),
        c.way(EXPLORE, back(4), 9, back(3)),
        c.way(EXPLORE, "radar_b3_1", 9, back(4), around=around(("B2_1", DREG, DREG, DREG), ("B2_2", DREG, DREG))),
        c.way(EXPLORE, "L2BOSS表演雷达", 9, "radar_b3_1")]
    c.title = HUNT
    vanok, room = "万诺克，电弧大师", c.back(back(6))
    control = [
        c.stay(STOP, vanok, 5, shows=around(vanok), back=room),
        c.way(BACKDOOR, "控制室交互开关", 4, back(6)),
        {**c.capture(CAPTURE, "控制室占领点", CAPTURED), "waves": [
            (2, around(("魔眼R", SERVITOR), ("DregR", DREG, DREG, DREG))), (12, around(("DregF", DREG, DREG, DREG), ("勇士R", ELITE, ELITE))),
            (22, around(("DregL", DREG, DREG, DREG), ("勇士L", ELITE, ELITE), ("狙击兵", MARKSMAN))),
            (32, around(("DregF1", DREG, DREG), ("冲脸", WRETCH, SHANK, SHANK))),
            (40, around(("魔眼L", SERVITOR), ("控制室勇士", ELITE, ELITE), ("冲脸2", MARAUDER)))]}]
    c.title = DIVE
    lake = [
        c.way(MACHINE, back(7), 9, back(6), around=around(("TheEnd", EXPLODER, EXPLODER))),
        c.way(TUNNEL, "水下长廊起始点", 10, back(7), around=around(*((f"B4_暗杀{n}", DREG) for n in (1, 2, 3, 4)), ("B4_惹眼狙击", MARKSMAN))),
        c.way(TUNNEL, "水下开始刷怪雷达", 9, back(8)),
        c.fight(TUNNEL, ("水下大飞机", HEAVY), ("水下近战", WRETCH, WRETCH, MARAUDER), ("水下dreg", DREG, DREG, DREG, DREG), ("水下勇士伴生", SHANK, SHANK),
                back=c.back(back(8))),
        c.fight(TUNNEL, ("水下魔眼", SERVITOR), ("水下勇士", ELITE, ELITE), ("水下狙击小飞机1", SHANK, SHANK), ("水下狙击小飞机2", SHANK, SHANK),
                ("水下迫击炮队长", ELITE), back=c.back(back(8))),
        c.way(POWER, back(9), 9, back(8)),
        c.way(POWER, back(10), 9, back(9))]
    c.title = UP
    shaft = [
        c.fight(ACTIVATE, ("B4_电梯杂兵", DREG, DREG, DREG, DREG), ("B4_队长", ELITE), ("B4_队长1", ELITE), ("B4_电梯刺客L", MARAUDER), ("B4_电梯刺客R", WRETCH),
                back=c.back(back(10))),
        c.way(ACTIVATE, "通用交互物1", 4, back(10)),
        c.way(ELEVATOR, back(11), 9, back(10))]
    c.title = RECAPTURE
    boss, servitors = "Thunder Captain_RG-Strike1_ThunderCaptain_Final 0005", ("左侧闪电魔眼", "右侧闪电魔眼")
    top = c.back(back(11))
    storm = [
        c.fight(VANOK, boss, back=top, until=SHIELD, sets=c.sets(**dict.fromkeys(DRAWS)), help=[
            (0.85, around(("B5_飞机L", SHANK, SHANK, SHANK), ("B5_飞机R", SHANK, SHANK, SHANK))), (0.7, around(("B5_人形主力", DREG, DREG, DREG, ELITE)))]),
        c.fight(CORES, *servitors, back=top, stands=around(boss), sets=c.sets(**dict.fromkeys(DRAWS, GONE), 召唤魔眼特效L=None, 召唤魔眼特效R=None)),
        c.smash(CORES, ELITE, courses.TOWER, "充能塔L", "充能塔R", back=top, stands=around(boss), sets=c.sets(
            召唤魔眼特效L=GONE, 召唤魔眼特效R=GONE, 核心逸出电流_L=None, 核心逸出电流_R=None), bursts=c.bursts(
                充能塔L=("核心碎裂特效L",), 充能塔R=("核心碎裂特效R",))),
        c.fight(VANOK, boss, back=top, starts=SHIELD, sets=c.sets(核心逸出电流_L=GONE, 核心逸出电流_R=GONE), help=[
            (0.53, around(("B5_刺客L", MARAUDER), ("B5_刺客R", MARAUDER), ("B5_飞机R", SHANK, SHANK))),
            (0.4, around(("B5_近战L", WRETCH), ("B5_近战R", WRETCH), ("B5_勇士", ELITE, ELITE)))])]
    return way_in + hall + control + lake + shaft + storm
