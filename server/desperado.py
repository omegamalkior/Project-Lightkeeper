"""The mission "Desperado" (dungeon 602701, level script `M9`): Wolf goes into the firebase of the Cabal alone, and meets Buhr. Read off a video
like rescue.py (docs/missions.md). After Buhr has won, one flies through the base as Wolf's Ghost there, past guards that must not see it. That
part is missing here: Saladin comes at once."""
import courses

MISSION = 602701
# Texts by their number, as in rescue.py
SOLO, BEAST, ESCAPE = "441415781", "9388296", "2770024687"  # the titles
INVADE, FIREBASE, DEEP, LABORATORY, TERMINAL, DOWNLOAD, DEFEND, REMAINING = (
    "2340969735", "2501051708", "971309890", "2725871978", "1505767394", "2729804594", "38919765", "1214460784")
REACTOR, DEEPER, ELIMINATE, WITH, VENT, SIDE, CHECK = (
    "2099956702", "3534083158", "742297141", "3340186710", "1956145963", "2762117220", "1526225203")
LEGIONARY, VIGIL, BEASTS, PSION, CENTURION, DECURION, COLOSSUS, GLADIATOR, INCENDIOR, FLYER = (
    "Common_Cabal_Legionary_SlugRifle_Normal", "Common_Cabal_Legionary_ShotGun_Elite", "Common_Cabal_WarBeast_Default_Normal",
    "Common_Cabal_Psion_SniperRifle_Elite", "Common_Cabal_Centurion_BFG_Elite", "Common_Cabal_Centurion_Bolter_Head",
    "Common_Cabal_Colossus_HeavySlugThrower_Head", "Common_Cabal_Gladiator_Cleaver_Elite", "M9_Cabal_Incendior_MagmaThrower_Elite_Jetpack",
    "M9_Cabal_Centurion_BFG_Elite_Jetpack")
WARD = 0.55  # what the bar of Thagrius showed when nothing hurt him for a while
MEETING = 12  # seconds with Buhr: nothing hurts him, and then the film comes


def says(*lines):
    return [(wait, "camp_ch02_M9_M9_" + name) for wait, name in lines]


def story():
    """For missions.plan."""
    c = courses.Script(MISSION, SOLO)
    if not c.things:
        return []

    def back(number):
        return f"复活点 (阶段)_{number:02}"

    def near(name):
        return "触发器_" + name

    def groups(*wanted):
        return [("刷怪笼_" + name, *kinds) for name, *kinds in wanted]

    def around(*wanted):
        return [enemy for group in groups(*wanted) for enemy in c.group(*group)]
    cave = [
        c.way(INVADE, near("01_2"), 9, back(1), lines=says((1.0, "01"))),
        c.way(INVADE, near("02_1"), 9, back(1), lines=says((7.0, "02")), around=around(
            ("01_1", LEGIONARY, LEGIONARY), ("01_2", LEGIONARY), ("01_3", BEASTS, BEASTS))),
        c.way(INVADE, back(3), 9, back(2), lines=says((4.0, "02_1")))]
    c.title = BEAST
    yard = [
        c.fight(FIREBASE, "蝎型炮台_03", *groups(("03_1_2", LEGIONARY, LEGIONARY), ("03_1_3", LEGIONARY), ("03_1_4", LEGIONARY), ("03_1_5", LEGIONARY)),
                back=c.back(back(3)), lines=says((3.0, "02_1_1"))),
        c.fight(FIREBASE, *groups(("03_2_1", VIGIL, LEGIONARY, LEGIONARY))),
        c.fight(FIREBASE, *groups(("03_3_1_Head", DECURION), ("03_3_2_Normal", LEGIONARY, LEGIONARY))),
        c.way(DEEP, back(4), 8, back(3), lines=says((0.3, "03"))),
        c.way(DEEP, back(22), 9, near("04_2"), lines=says((3.0, "04"), (10.0, "04_1"))),
        c.way(DEEP, back(5), 9, back(22), around=around(("04_1", VIGIL, LEGIONARY), ("04_2", LEGIONARY, LEGIONARY), ("04_3", VIGIL, LEGIONARY))),
        c.way(LABORATORY, "交互物_05_1", 5, back(5), lines=says((0.3, "05"))),
        c.stay(LABORATORY, "交互物_05_1", 20, *says((5.0, "05_1")))]
    works = [
        c.way(DEEP, back(20), 9, back(5), lines=says((3.0, "05_3")), around=around(("05_0", COLOSSUS))),
        c.way(DEEP, back(21), 9, back(20)),
        c.way(DEEP, near("05_8"), 9, back(21), lines=says((22.0, "05_3_1")), around=around(
            ("05_1_Legionary_Down", LEGIONARY, LEGIONARY, LEGIONARY), ("05_2_Sniper_R", PSION), ("05_3_Sniper_L", PSION),
            ("05_4_Shotgun", VIGIL, VIGIL), ("05_4_Legionary", LEGIONARY, LEGIONARY))),
        c.way(DEEP, near("06_1"), 9, near("05_8")),
        c.way(DEEP, back(6), 9, near("06_1"), lines=says((1.0, "05_4"))),
        c.way(TERMINAL, "交互物_06", 6, back(6)),
        c.stay(DOWNLOAD, "交互物_06", 5, *says((0.3, "05_5"))),
        c.fight(DEFEND, *groups(("06_1_N", LEGIONARY, LEGIONARY), ("06_1_E", LEGIONARY, LEGIONARY)), back=c.back(back(6)), lines=says((0.3, "05_6"))),
        c.fight(DEFEND, *groups(("06_2_N", LEGIONARY, LEGIONARY), ("06_2_E", BEASTS, BEASTS, BEASTS))),
        c.fight(DEFEND, *groups(("06_3_N1", VIGIL), ("06_3_N2", LEGIONARY), ("06_3_E", CENTURION, LEGIONARY)), lines=says((0.3, "05_7"))),
        c.fight(REMAINING, *groups(("06_4_H", GLADIATOR), ("06_4_E+N", DECURION, LEGIONARY)), lines=says((0.3, "05_8")))]
    reactor = [
        c.way(DEEP, back(7), 9, back(6), lines=says((0.3, "05_9"))),
        c.way(DEEP, back(8), 9, back(7), lines=says((2.0, "06"))),
        c.way(REACTOR, near("08_Center"), 9, back(8), lines=says((0.3, "06_1"))),
        c.stay(REACTOR, near("08_Center"), 21, *says((1.0, "06_2"), (13.0, "08"))),
        c.way(REACTOR, back(9), 8, back(8)),
        c.way(DEEPER, near("09_2"), 9, back(9), lines=says((0.3, "11"))),
        c.fight(DEEPER, ("刷怪笼_09_电梯", VIGIL, LEGIONARY, LEGIONARY, INCENDIOR), "蝎型炮台_09_1", "蝎型炮台_09_2", back=c.back(near("09_2"))),
        c.way(DEEPER, back(27), 9, back(27), take=c.back(back(27)), lines=says((0.3, "11_0"))),
        c.way(DEEPER, near("10_2"), 8, back(27), lines=says((0.3, "11_1")))]
    boss = [
        c.fight(ELIMINATE, "萨格里乌斯，技术军士长", back=c.back(back(10)), lines=says((0.3, "11_3")),
                help=[(0.8, around(("10_2_1", LEGIONARY, LEGIONARY), ("10_2_2", LEGIONARY, LEGIONARY))),
                      (0.25, around(("10_4_1", FLYER), ("10_4_2", LEGIONARY)))],
                wards=[(WARD, around(("10_3_1", LEGIONARY, LEGIONARY), ("10_3_2", LEGIONARY, LEGIONARY)), None)]),
        c.way(DEEPER, back(25), 9, back(25), lines=says((0.3, "12"))),
        c.way(DEEPER, near("11_2"), 9, back(25)),
        c.way(DEEPER, near("11_5"), 8, back(11), lines=says((0.3, "12_0"))),
        c.stay(DEEPER, near("11_5"), MEETING, *says((0.3, "12_1")), shows=c.group("布尔_M10_Cabal_Centurion_BFG_Boss_M9")),
        {"movie": "iec_m9_mid01_new"},
        {"movie": "iec_m9_mid02_new", "take": c.back(back(14)), "people": c.people("M9", "萨拉丁")}]
    c.title = ESCAPE
    escape = [
        c.way(WITH, near("14_0"), 9, back(14), lines=says((0.3, "20"), (3.0, "15"), (8.0, "16"))),
        c.way(VENT, near("14_2"), 9, back(15), lines=says((0.3, "17"))),
        c.way(VENT, near("14_4"), 9, back(16), lines=says((3.0, "15_1"))),
        c.way(SIDE, near("14_6"), 9, back(17), lines=says((0.3, "15_2"))),
        c.way(SIDE, near("14_7"), 9, back(18), lines=says((0.3, "20_2")), people=[]),
        c.way(CHECK, back(19), 8, back(18)),
        {"movie": "iec_m9_outro_new"}]
    return cave + yard + works + reactor + boss + escape
