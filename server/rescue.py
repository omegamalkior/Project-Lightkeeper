"""The mission "Surrounded" (dungeon 601301, level script `M3`): Jiangshi is under attack. Its course is read off a video of the live game
(docs/missions.md): what the player had to do and when, what one hears, and who came. A line is found by its words, and so has its real id. The
places are those of the level script. A video does not tell how many enemies a group has: that is counted on the pictures, as far as one sees
them, and which group it was is told by its name and its place."""
import courses

MISSION = 601301
# Texts by their number (murmur3 of the name, which is not known): the tables of the client have them like this, too
INFERNO, STAND, EYE = "1328642195", "2004639953", "3361244234"  # the titles
SURVIVORS, REPEL, CHECK, HALL, DEFEND, CONSULT, FOLLOW, DEFEAT = (
    "594775093", "4215158524", "1663996936", "31334766", "1814240601", "242639865", "4135093376", "794132206")
DREG, WRETCH, VANDAL, MARKSMAN, CAPTAIN, SHANK, SERVITOR = (
    "Common_Fallen_Dreg_Pistol_Normal", "Common_Fallen_Wretch_Spear_Normal", "Common_Fallen_Vandal_Rifle_Normal",
    "Common_Fallen_Vandal_WireRifle_Normal", "Common_Fallen_Captain_MoltenWelder_Elite", "Common_Fallen_Shank_Exploder_Normal",
    "Common_Fallen_Servitor_Default_Elite")
FLEES, AGAIN, NEARLY = 0.78, 0.42, 0.15  # what the bar of the boss showed: he flees, is protected once more, and "It's almost down!"


def says(*lines):
    return [(wait, "camp_ch01_M3_" + name) for wait, name in lines]


def story():
    """For missions.plan."""
    c = courses.Script(MISSION, INFERNO)
    if not c.things:
        return []
    crossing = c.people("M3", "[N]木鹰", "[N]倒下的游击队员2", "[N]战斗游击-十字路0", "[N]战斗游击-十字路1", "[N]战斗游击-十字路2", "[N]战斗游击-十字路3")
    station = c.people("M3", "[N]侧翼游击L", "[N]侧翼游击L1", "[N]侧翼游击R", "[N]侧翼游击R1", "[N]L战斗游击", "[N]M1战斗游击", "[N]B1战斗游击")
    first = [
        {"movie": "iec_m3_intro_new"},
        c.way(SURVIVORS, (-139.9, 44.0, -69.7), 14, "[RP]1", lines=says((1.0, "01"), (18.0, "02")), around=[
            enemy for name in ("近", "近1", "近2", "远1", "远2", "远3") for enemy in c.group("1拾荒呆逼-" + name)]),
        c.way(SURVIVORS, "[RP]3路口尽头复活点", 9, lines=says((0.5, "03")), people=crossing),
        c.fight(REPEL, ("2-第一波近处1", DREG, DREG), ("2-第一波近处2", DREG, DREG), ("2-第一波右侧rifile", VANDAL), ("2-第一波队长", CAPTAIN),
                back=c.back("[RP]3路口尽头复活点"), lines=says((0.3, "04"), (9.0, "0401"))),
        c.fight(REPEL, ("2-第二波突进1", DREG, DREG), ("2-第二波突进2", DREG, DREG)),
        c.way(CHECK, "[R]IEC播放", 6, lines=says((0.2, "06"))),
        {"movie": "iec_m3_mid_new"},
        c.fight(CHECK, ("2-第一波左侧", *[SHANK] * 5), back=c.back("[RP]5十字路口复活点2")),
        c.way(HALL, (-96.6, 46.5, 53.9), 9, "[RP]5十字路口复活点2"),
        c.way(HALL, "[R]3-2玩家到达桥", 12, lines=says((2.0, "10"), (12.0, "08")), around=[
            enemy for name in ("左1", "左2", "左3", "中1", "中2", "右1", "右3") for enemy in c.group("爆炸飞机" + name)]),
        c.way(HALL, "[R]阿月拉出现", 14, around=c.group("自爆刷怪笼1", SHANK, SHANK, SHANK) + c.group("自爆刷怪笼2", SHANK, SHANK))]
    c.title = STAND
    second = [
        c.way(DEFEND, (-87.1, 64.0, 244.5), 14, lines=says((0.3, "09")), people=station),
        c.way(DEFEND, "6-车站复活点", 10),
        c.fight(DEFEND, ("车站前跳下怪", VANDAL), ("车站前飞船怪", DREG, DREG), ("4-第零波手枪1", DREG, DREG), ("4-第零波手枪2", DREG, DREG),
                back=c.back("6-车站复活点"), lines=says((0.5, "52")), rest=4.0),
        c.fight(DEFEND, ("4-第一波dreg1", DREG, DREG), ("4-第一波dreg2飞船", DREG, DREG, VANDAL), ("4-第一波dreg3", DREG, DREG),
                lines=says((0.3, "11"), (3.0, "13"), (18.0, "0901"))),
        c.fight(DEFEND, ("4-第二波dreg1", DREG, DREG), ("4-第二波dreg3+vandal", DREG, VANDAL), ("4-第二波近战1", WRETCH), ("4-第二波近战2", WRETCH, WRETCH),
                ("4-第二波狙击1", MARKSMAN), back=c.back("7-车站复活点")),
        c.fight(DEFEND, ("4-第三波魔眼+队长飞船", SERVITOR, CAPTAIN), ("4-第三波dreg2飞船", DREG, DREG), ("4-第三波近战2", WRETCH), ("4-第三波近战3", WRETCH),
                lines=says((4.0, "0902"))),
        c.way(CONSULT, "阿月拉1", 6, lines=says((0.2, "72")), people=station + c.people("M3", "阿月拉1")),
        {"chat": "camp_ch01_M3_68", "quest": STAND},
        c.way(FOLLOW, (-224.0, 52.0, 251.7), 11, "7-车站复活点", lines=says((0.5, "07")), people=station)]
    c.title = EYE
    third = [
        c.fight(DEFEAT, "究极乙太魔眼", back=c.back("8-车站复活点"), lines=says((1.0, "14")), until=FLEES),
        c.fight(DEFEAT, ("M3_强化魔眼", "M3_Fallen_PrimeServitor_Boss"), back=c.back("8-车站复活点"), starts=FLEES, lines=says((0.3, "19"), (8.0, "71")),
                wards=[(1, c.group("7-第一个BOSS伴生魔眼1") + c.group("6-boss逃离后刷怪", DREG, DREG, DREG) + c.group("6-第二波怪物左", DREG, DREG), None),
                       (AGAIN, c.group("7-BOSS伴生魔眼1") + c.group("7-BOSS伴生魔眼2"), "camp_ch01_M3_18")],
                cries=[(NEARLY, "camp_ch01_M3_26")], help=[(0.6, c.group("7-第一波远程1", DREG, DREG, VANDAL)),
                                                           (0.3, c.group("7-第二波wrech", WRETCH, WRETCH))]),
        {"movie": "iec_m3_outro001_new"}, {"movie": "iec_m3_outro002_new"}]
    return first + second + third

