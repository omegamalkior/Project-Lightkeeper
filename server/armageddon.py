"""The mission "Armageddon" (dungeon 602901, level script `M10`), the last one of the campaign: everybody attacks the firebase, and Wolf meets Buhr
again. Read off a video like rescue.py (docs/missions.md). In the last fight Wolf has the armor of a Sentinel there, with attacks of its own.
Here he fights as he is."""
import courses

MISSION = 602901
# Texts by their number, as in rescue.py
TITLE, MINDSPACE, CORE = "2621761143", "3714052202", "1410098521"  # the titles
INVADE, ASSAULT, DEEP, FIREBASE, FIND, LABORATORY, DOOR, FORWARD, COMBATANTS = (
    "2340969735", "631879157", "971309890", "2501051708", "648177013", "3253383798", "2904008678", "2610798584", "2794580947")
DEVICE, EXPLORE, PSIONS, ACCEPT, CONNECT, HANGAR, TOWER, BUHR, GUARDIAN = (
    "210801213", "2786064315", "1181468547", "2955070946", "3304893947", "2979011452", "264749033", "187863862", "1857840753")
LEGIONARY, SHOTGUN, VIGIL, PHALANX, STRONG, BEAST, PSION, GLADIATOR, INCENDIOR, CENTURION = (
    "Common_Cabal_Legionary_SlugRifle_Normal", "Common_Cabal_Legionary_ShotGun_Normal", "Common_Cabal_Legionary_ShotGun_Elite",
    "Common_Cabal_Phalanx_SlugRifle_Normal", "Common_Cabal_Phalanx_SlugRifle_Elite", "Common_Cabal_WarBeast_Default_Normal",
    "Common_Cabal_Psion_SniperRifle_Normal", "Common_Cabal_Gladiator_Cleaver_Elite", "Common_Cabal_Incendior_MagmaThrower_Elite",
    "Common_Cabal_Centurion_BFG_Elite")
SHIELD = 28  # seconds in which nothing hurts Buhr, until the shockwave comes
# The parts of the map that are the dream of the Sentinel. The client hides them until it is told. The first visit needs some of the later ones
# as well: without them there is no ground
DREAM = [*(f"M10_10_Giant1{part}" for part in ("", "_1", "_2", "_3", "_Sit", "_Add")),
         *(f"M10_11_Giant2{part}" for part in ("", "_1", "_2", "_3", "_Stand", "_Add")), "m10_11_giant2_1a", "m10_11_giant2_1b",
         *(f"M10_12_Giant_End{part}" for part in ("", "_1", "_2", "_3", "_4", "_5")), *(f"m10_12_giant_end_{part}" for part in range(6, 12))]
CREDITS = 600  # the last film has them: in the video it took seven minutes
BEATEN, OVER = 0.93, 0.07  # what his bar showed: he strikes Wolf down, and the film with the end of the fight


def says(*lines):
    return [(wait, "camp_ch02_M10_" + name) for wait, name in lines]


def story():
    """For missions.plan."""
    c = courses.Script(MISSION, TITLE)
    if not c.things:
        return []

    def back(number):
        """The name of a checkpoint."""
        return next(name for name in c.by if name and name.startswith(f"复活点 (阶段)-{number}"))

    def near(name):
        return next(name_ for name_ in c.by if name_ in ("雷达-" + name, "【雷达】" + name))

    def around(*groups):
        return [enemy for group in groups for enemy in c.group(*(group if isinstance(group, tuple) else (group,)))]

    def people(*names):
        return c.people("M10", *names)
    square, first, after, before, armory, bridge, hangar = "广场-", "1号-", "2号后-", "2号前-", "武器库-", "廊桥-", "机库-"
    gate = [
        {"movie": "iec_m10_intro_new", "people": people(*(f"维里迪亚民兵_{n}" for n in range(1, 11)))},
        c.way(INVADE, near("步兵前压"), 12, lines=says((1.0, "01"), (12.0, "07"))),
        c.way(INVADE, near("大门kabr表演"), 10, near("判断玩家开始移动"), lines=says((3.0, "09")), around=around(
            *(f"方阵士兵_{n}" for n in (1, 2, 3, 5, 6, 7, 8)), "大门-炮台1", "大门-炮台2")),
        c.way(ASSAULT, near("通过前门"), 9, near("大门kabr表演"), lines=says((0.3, "12")), around=around(
            ("首战-菲恩娜拉攻击军团士兵1", LEGIONARY, LEGIONARY))),
        c.way(ASSAULT, back(12), 9, back(11), lines=says((3.0, "13"), (8.0, "04")), people=[], around=around(
            ("首战-军团士兵1", VIGIL, LEGIONARY), ("首战-军团士兵2", LEGIONARY, LEGIONARY))),
        c.way(DEEP, near("广场艾可拉表演"), 9, back(12), lines=says((6.0, "14")))]
    yard = [
        c.fight(FIREBASE, *(f"{square}坠毁飞船小怪{n}" for n in (1, 2, 3)), square + "坠毁飞船角斗士", back=c.back(back(20)),
                lines=says((0.3, "18"), (4.0, "22"))),
        c.fight(FIREBASE, "十夫长_1", (square + "装甲兵小怪", LEGIONARY, LEGIONARY, LEGIONARY)),
        c.way(FIND, near("窄道表演"), 9, back(20), lines=says((3.0, "25"))),
        c.way(FIND, near("窄道放狗"), 9, back(30), lines=says((3.0, "29"), (8.0, "33"))),
        c.fight(LABORATORY, *((f"{first}狗子{n}", BEAST, BEAST) for n in (1, 2, 3)), (first + "喷子", INCENDIOR, SHOTGUN), back=c.back(back(40))),
        c.way(FIND, "交互物-实验室", 7, back(40), lines=says((4.0, "37"))),
        c.stay(DOOR, "交互物-实验室", 4, *says((2.0, "40")), levels=DREAM),
        c.way(FORWARD, near("第二次巨像头颅对话"), 9, back(50), lines=says((0.3, "53"), (4.0, "54"))),
        c.fight(COMBATANTS, before + "百夫长", (before + "前排小兵", LEGIONARY, LEGIONARY, SHOTGUN), (before + "盾兵", PHALANX, PHALANX),
                (before + "辅助士兵1", PSION), (before + "辅助士兵2", PSION), back=c.back(back(57)), lines=says((14.0, "56"))),
        c.way(DEVICE, "交互物-2号", 5, back(55)),
        c.stay(DEVICE, "交互物-2号", 11, *says((1.0, "59")))]
    c.title = MINDSPACE
    dream = [
        c.way(EXPLORE, near("巨像对话"), 12, back(51), take=c.back(back(51)), lines=says((6.0, "64"))),
        c.fight(PSIONS, "巨像1-灵能士兵1", back=c.back(back(52)), take=c.back(back(52))),
        c.fight(PSIONS, "巨像1-灵能士兵2", back=c.back(back(53)), lines=says((0.3, "66"))),
        c.fight(PSIONS, "巨像1-灵能士兵3", back=c.back(back(54)), lines=says((0.3, "68"))),
        c.way(ACCEPT, near("进入巨像力量"), 6, back(54), lines=says((0.3, "70"), (3.0, "71")))]
    c.title = CORE
    dream += [c.stay(CONNECT, "交互物-巨像武器", 4), {"movie": "iec_m10_mid01"}]
    c.title = TITLE
    works = [
        c.fight(COMBATANTS, (after + "百夫长", CENTURION), *((f"{after}战兽{n}", BEAST) for n in (1, 2, 3)), (after + "角斗士1", GLADIATOR),
                (after + "角斗士2", INCENDIOR), (after + "士兵1", LEGIONARY, LEGIONARY), (after + "士兵2", LEGIONARY), take=c.back("存盘点1回来"),
                back=c.back("存盘点1回来"), lines=says((0.5, "73"))),
        c.way(FIND, back(58), 8, back(57), lines=says((0.3, "76"))),
        c.way(FIND, back(60), 9, back(60), take=c.back(back(60)), lines=says((0.3, "79"))),
        c.fight(HANGAR, (armory + "盾兵小队0", STRONG, STRONG, LEGIONARY), (armory + "盾兵1", STRONG), (armory + "盾兵2", STRONG), (armory + "盾兵3", STRONG),
                (armory + "盾兵4", STRONG), (armory + "军团士兵1", LEGIONARY, LEGIONARY), (armory + "军团士兵2", LEGIONARY, LEGIONARY),
                back=c.back(back(60)), lines=says((8.0, "85"))),
        c.fight(HANGAR, armory + "装甲兵", (armory + "角斗士", GLADIATOR), (armory + "角斗士1", GLADIATOR), (armory + "军团士兵3", LEGIONARY, LEGIONARY),
                (armory + "军团士兵4", LEGIONARY)),
        c.way(TOWER, near("靠近大R"), 9, back(60), lines=says((2.0, "85_1"), (10.0, "86"), (16.0, "86_2")), people=people("萨拉丁_1")),
        c.stay(TOWER, near("靠近大R"), 24, *says((0.3, "86_3"), (14.0, "88"))),
        c.way(FIND, back(65), 9, back(62), lines=says((0.3, "95")), people=[]),
        c.way(FIND, near("廊桥艾可拉对话"), 9, back(65), around=around((bridge + "盾兵1", PHALANX, LEGIONARY))),
        c.way(FIND, back(67), 9, near("廊桥艾可拉对话"), around=around((bridge + "盾兵", PHALANX, PSION), (bridge + "辅助士兵2", PSION))),
        c.way(FIND, near("关机库门"), 8, back(67)),
        c.fight(HANGAR, (hangar + "盾兵2", STRONG, VIGIL, LEGIONARY), (hangar + "狗子", BEAST, BEAST, BEAST), back=c.back(back(70))),
        c.way(FIND, near("机库艾克拉出现"), 9, back(70), lines=says((0.3, "9804"))),
        c.way(FIND, near("机库Boss对话"), 9, back(72), lines=says((0.3, "9805"), (5.0, "9808"))),
        c.way(FIND, near("卡巴尔士兵垃圾话"), 9, back(80), take=c.back(back(80)))]
    guards = [enemy for n in range(1, 9) for enemy in c.group(f"角斗士_{n}")] + [
        enemy for n in range(9, 17) for enemy in c.group(f"角斗士{n}")]
    buhr = "布尔_M10_Cabal_Centurion_BFG_Boss 0004"
    boss = [
        c.way(BUHR, back(81), 10, back(80), lines=says((0.3, "9810")), stands=guards),
        c.stay(BUHR, back(81), SHIELD, *says((0.3, "9810_1"), (5.0, "9810_2"), (17.0, "9810_3"), (20.0, "9811")), back=c.back(back(81)),
               shows=c.group(buhr)),
        c.fight(BUHR, buhr, back=c.back(back(81)), until=BEATEN, lines=says((0.3, "9811_1")), cries=[(0.96, "camp_ch02_M10_9812")]),
        c.stay(BUHR, back(82), 13, *says((0.5, "9814")), take=c.back(back(82)), shows=c.group("布尔_下层"))]
    c.title = MINDSPACE
    end = [
        c.way(EXPLORE, near("幻觉2脚底消融3"), 9, back(85), take=c.back(back(85)), lines=says((0.3, "9816"), (7.0, "9818_1"))),
        c.way(EXPLORE, near("到达巨像顶部"), 12, near("幻觉2脚底消融3"), lines=says((6.0, "9818_2"))),
        c.way(GUARDIAN, near("进入巨像力量2"), 8, near("到达巨像顶部"), lines=says((0.3, "9820"))),
        {"movie": "iec_m10_mid02", "take": c.back(back(82))}]
    c.title = TITLE
    end += [
        c.fight(BUHR, "布尔_下层", back=c.back(back(82)), starts=BEATEN, until=OVER, lines=says((6.0, "M10_9Boss_05"))),
        {"movie": "iec_m10_mid03"}, {"movie": "iec_m10_outro_new", "timeout": CREDITS}]
    return gate + yard + dream + works + boss + end
