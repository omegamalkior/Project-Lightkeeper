"""The mission "Forgotten Bounty" (dungeon 601401, level script `M5`): Kevarrh leads Wolf to a crashed Ketch, where a weapon from Riis lies.
Read off a video like rescue.py (docs/missions.md). Four texts of that video are not in the client's tables any more; what they say now stands
in their place."""
import courses

MISSION = 601401
# Texts by their number, as in rescue.py
GUIDANCE, UNKNOWN, DAREDEVIL, STEALING, POWER = "4205431542", "25474833", "2199411561", "2222960040", "2598229147"  # the titles
FORWARD, CHECK, GUARDS, LIFT, EXPLORE, INSIDE, BRIDGE, CONSOLE = (
    "2610798584", "1663996936", "1016935764", "98827928", "329796273", "2372595845", "708801605", "1615149105")
SEARCH, ENGINE, DEFEND, PROCEED, CURRENTS, VENT, ENTER, ARTIFACT, SORRIKS = (
    "4284253132", "3059832147", "2396131190", "779187042", "2650305163", "132310695", "1213634651", "322218841", "2563432832")
DREG, WRETCH, VANDAL, MARKSMAN, SERVITOR, SHANK, EXPLODER, TRACER, HEAVY = (
    "Common_Fallen_Dreg_Pistol_Normal", "Common_Fallen_Wretch_Spear_Normal", "Common_Fallen_Vandal_Rifle_Normal",
    "Common_Fallen_Vandal_WireRifle_Normal", "Common_Fallen_Servitor_Default_Elite", "Common_Fallen_Shank_Pistol_Normal",
    "Common_Fallen_Shank_Exploder_Normal", "Common_Fallen_Shank_Sniper_Normal", "Common_Fallen_HeavyShank_Turret_Elite")
WARD, AGAIN, NEARLY, OVER = 0.6, 0.22, 0.14, 0.1  # what the bar of Sorriks showed: twice nothing hurt him for a while, and then a film came


def says(*lines):
    return [(wait, "camp_ch01_M5_" + name) for wait, name in lines]


def story():
    """For missions.plan."""
    c = courses.Script(MISSION, GUIDANCE)
    if not c.things:
        return []

    def back(number):
        """The name of a checkpoint."""
        return next(name for name in c.by if name and name.startswith(f"【复活点】{number}-"))

    def around(*groups):
        return [enemy for group in groups for enemy in c.group(*group)]

    def kevarrh(x, y, z):
        return c.people("M5", ("轲斡儿", (x, y, z)))
    body, lift, engine = c.spot("尸体交互"), c.spot("重力电梯开关"), "[引擎室]"
    outside = [
        {"movie": "iec_m5_intro_new", "people": c.people("M5", "轲斡儿")},
        {"chat": "camp_ch01_M5_011", "quest": GUIDANCE},
        c.way(FORWARD, "尸体交互", 7, back(0), lines=says((3.0, "40")), people=kevarrh(body[0] + 2, body[1], body[2] - 1)),
        c.stay(CHECK, "尸体交互", 8, *says((0.3, "36"))),
        c.way(FORWARD, "【步骤1】山腹遇第一拨怪后", 9, back(0), lines=says((0.5, "01")), people=kevarrh(*lift)),
        c.fight(GUARDS, ("1-2 dreg3", DREG), ("1-2 dreg1", DREG, DREG), ("1-2 dreg2", DREG, DREG), ("1-2 vandal", MARKSMAN), back=c.back(back(15))),
        c.way(LIFT, "重力电梯开关", 6, back(15), lines=says((0.3, "14"), (7.0, "02")))]
    c.title = UNKNOWN
    ketch = [
        c.way(EXPLORE, back(11), 9, back(14), lines=says((2.0, "03")), take=c.back(back(14)), people=[]),
        c.way(INSIDE, "【刚进飞船下跳管道】雷达", 9, back(11), around=around(
            ("初始-dreg", DREG, DREG), ("初始-枪兵1", WRETCH, WRETCH), ("初始-魔眼+vandal", SERVITOR, VANDAL))),
        c.way(INSIDE, "电流1完成雷达", 9, back(16), lines=says((1.0, "28"))),
        c.way(BRIDGE, "电流2开始雷达", 9, back(1), around=around(("【步骤1】0shank1", SHANK), ("【步骤1】0shank2", SHANK), ("【步骤1】0sniper1", TRACER))),
        c.way(BRIDGE, back(12), 8, back(1)),
        c.fight(GUARDS, *((f"【步骤1】shank{n}", SHANK, SHANK) for n in (1, 2, 3)), *((f"【步骤1】sniper{n}", TRACER) for n in (1, 2, 3)),
                back=c.back(back(12))),
        c.fight(GUARDS, ("强劲堕落者侦察机_1", HEAVY)),
        c.way(FORWARD, "【开关前】台词雷达", 8, back(12)),
        c.way(CONSOLE, "大门开关1", 4, back(12), lines=says((0.3, "17"))),
        {"movie": "iec_m5_wanjiazhuiluo", "take": c.back(back(2)), "people": c.people("M5", "木鹰1")},
        {"chat": "camp_ch01_M5_012", "quest": UNKNOWN}]
    c.title = DAREDEVIL
    below = [
        c.way(SEARCH, "电流房前屏障开关", 6, back(2), lines=says((1.0, "41"), (6.0, "08"))),
        c.way(SEARCH, back(7), 9, back(3), lines=says((1.0, "42")), around=around(
            ("【步骤2】1-shank", SHANK, SHANK), ("【步骤2】1-sniper1", TRACER), ("【步骤2】1-sniper2", TRACER))),
        c.way(SEARCH, "【步骤2】2-自爆教学", 9, back(7), around=around(("【步骤2】2-自爆教学", EXPLODER, EXPLODER, EXPLODER))),
        c.way(ENGINE, back(40), 8, back(7)),
        c.way(ENGINE, back(41), 9, back(40), lines=says((3.0, "38")), around=around(
            (engine + "1-shank1", SHANK, SHANK), (engine + "1-shank2", SHANK, SHANK))),
        c.way(ENGINE, back(42), 9, back(41)),
        c.way(ENGINE, back(5), 8, back(42)),
        c.way(CONSOLE, "引擎开关", 5, back(5), lines=says((0.3, "19"))),
        c.fight(DEFEND, (engine + "1-hvyshank附属1", SHANK, SHANK), (engine + "1-hvyshank附属2", SHANK, SHANK), back=c.back(back(5)),
                lines=says((3.0, "20"))),
        c.fight(DEFEND, (engine + "1-hvyshank", HEAVY), (engine + "1-shank1", SHANK, SHANK), (engine + "1-shank2", SHANK), lines=says((8.0, "35"))),
        c.fight(DEFEND, (engine + "2-hvyshank1", HEAVY), (engine + "2-hvyshank附属1", SHANK, SHANK), (engine + "2-hvyshank附属2", SHANK, SHANK)),
        c.way(PROCEED, "【隔热门】台词触发雷达", 8, back(5), around=around((engine + "2-狙击1", TRACER), (engine + "2-狙击3", TRACER))),
        c.way(PROCEED, back(6), 8, back(6), lines=says((0.5, "43"))),
        c.way(CURRENTS, "雷达6", 9, back(6), around=around(("【引擎室后】自爆教学强化", EXPLODER, EXPLODER, EXPLODER)))]
    c.title = STEALING
    throne = [
        c.way(VENT, back(13), 7, back(6)),
        c.way(ENTER, "【进王座厅前】台词雷达", 9, back(13)),
        c.fight(ARTIFACT, *((f"【王座】魔眼波{n}", SERVITOR) for n in (1, 2)), *((f"【王座】shank{n}", SHANK, SHANK) for n in (1, 2)),
                back=c.back(back(8)), lines=says((2.0, "21"))),
        c.way(ARTIFACT, "武器台交互", 5, back(9), lines=says((0.3, "39"))),
        {"movie": "iec_m5_wanjiachaqiang", "take": c.back(back(9))}]
    c.title = POWER
    end = [
        c.fight(SORRIKS, ("1-dreg1", DREG, DREG), ("1-dreg2", DREG, DREG), ("1-近战1*2", WRETCH), back=c.back(back(9)), lines=says((0.3, "12"))),
        c.fight(SORRIKS, "索尼克斯，低语者_1", back=c.back(back(9)), lines=says((0.5, "09")), until=OVER,
                help=[(0.85, around(("2-dreg1", DREG, DREG), ("2-dreg2", DREG, DREG))),
                      (0.4, around(("3-dreg11", DREG, DREG), ("3-dreg22", DREG, DREG)))],
                wards=[(WARD, around(("2.5-shank1", SHANK, SHANK, SHANK), ("2.5-shank2", SHANK, SHANK, SHANK)), None),
                       (AGAIN, around(("3-vandal1", MARKSMAN), ("3-vandal2", MARKSMAN), ("3-dreg1", DREG, DREG), ("3-dreg2", DREG, DREG)), None)],
                cries=[(NEARLY, "camp_ch01_M5_32"), (OVER, "camp_ch01_M5_05")]),
        {"movie": "iec_m5_outro_new"}]
    return outside + ketch + below + throne + end
