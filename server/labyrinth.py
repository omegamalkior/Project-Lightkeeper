"""The mission "Labyrinth" (dungeon 602401, level script `story_labyrinth`): Harrow wakes the Vex under the Red Sea, and Wolf goes after her,
through their portals. Read off a video like rescue.py (docs/missions.md)."""
import courses

MISSION = 602401
# Texts by their number, as in rescue.py
FIND, COMBAT, CATCH, ZEPHYRUS, ESCAPE, HOME = "3154639789", "3255679301", "1791367393", "1909236348", "2770024687", "1872631127"  # the titles
SIGNAL, SQUAD, UNDER, FEND, VENTURE, GUARDS, PORTAL, PROCEED = (
    "143965784", "1900563812", "2538909801", "3397165259", "1009446521", "3132349881", "3806472738", "3942118669")
PLATFORM, DEFEAT, FOLLOW, NEXUS, OUT = "3623181683", "1743117519", "2436714495", "2853193399", "1790908934"
LEGIONARY, GOBLIN, ELITE, SNIPER, FANATIC, HARPY, IMP = (
    "Common_Cabal_Legionary_SlugRifle_Normal", "Common_Vex_Goblin_SlapRifle_Normal", "Common_Vex_Goblin_SlapRifle_Elite",
    "Common_Vex_Hobgoblin_LineRifle_Elite", "Common_Vex_Fanatic_SlapRifle_Normal", "Common_Vex_Harpy_SlapRifle_Normal",
    "Common_Vex_Harpy_LaserRifle_Elite")
OVER = 0.12  # so much of the bar of Zephyrus was left when the film came


def says(*lines):
    return [(wait, "camp_ch02_M8_" + name) for wait, name in lines]


def story():
    """For missions.plan."""
    c = courses.Script(MISSION, FIND)
    if not c.things:
        return []

    def around(*groups):
        return [enemy for group in groups for enemy in c.group(*(group if isinstance(group, tuple) else (group,)))]

    def harrow(name, place=None):
        return c.people("story_labyrinth", (name, place or name))
    near, meet, cave, deep, leap = "接近雷达-", "遭遇雷达-", "空洞雷达-", "地底雷达-", "穿越雷达-"
    room, hollow, below, jump = "遭遇刷怪-", "空洞刷怪-", "地底刷怪-", "穿越刷怪-"
    canyon = [
        c.way(SIGNAL, near + "卡巴尔视线", 12, lines=says((0.5, "01"))),
        c.way(SIGNAL, near + "进入广场", 10, near + "卡巴尔视线", lines=says((0.3, "03"))),
        c.fight(SQUAD, ("接近刷怪-广场下怪", LEGIONARY, LEGIONARY, LEGIONARY), "接近原型-高台士兵1", "接近原型-高台士兵2", "接近原型-高台百夫长",
                back=c.back(near + "进入广场")),
        c.way(UNDER, near + "洞穴中段", 9, near + "进入地下", lines=says((4.0, "07"))),
        c.way(UNDER, near + "建筑大厅靠后", 9, near + "洞穴中段"),
        c.way(UNDER, "阶段雷达-2遭遇开始", 9, near + "建筑大厅靠后", lines=says((0.3, "09"))),
        c.way(UNDER, meet + "进入房1", 9, "阶段雷达-2遭遇开始", lines=says((3.0, "10")), people=harrow("遭遇NPC-哈罗")),
        {"movie": "iec_m8_intro_new", "people": []}]
    c.title = COMBAT
    statue = [
        c.fight(FEND, (room + "房1波1前", GOBLIN, GOBLIN, GOBLIN, GOBLIN), (room + "房1波1后", ELITE, ELITE, GOBLIN), back=c.back(meet + "进入房1")),
        c.fight(FEND, (room + "房1波3左", ELITE, GOBLIN), (room + "房1波3前压", GOBLIN, GOBLIN, GOBLIN), (room + "房1波3右", GOBLIN, ELITE),
                back=c.back(meet + "靠近房1波3")),
        c.fight(FEND, (room + "房1波4上", SNIPER, SNIPER), (room + "房1波4中", GOBLIN, GOBLIN, ELITE), (room + "房1波4右", GOBLIN, GOBLIN, ELITE),
                back=c.back(meet + "靠近房1波4"))]
    c.title = FIND
    hall = [
        c.way(VENTURE, meet + "雕像大厅", 9, meet + "靠近房1波4", lines=says((0.3, "12"))),
        c.way(VENTURE, meet + "房3走廊", 9, meet + "雕像大厅", lines=says((2.0, "13"), (8.0, "14")), around=around(
            *(f"遭遇原型-房2自爆怪{side}{n}" for side in "左右" for n in (1, 2, 3)))),
        c.way(VENTURE, meet + "房3刷怪保底", 9, meet + "房3走廊", lines=says((1.0, "15")))]
    c.title = COMBAT
    guards = [
        c.fight(GUARDS, (room + "房3波1底层左", GOBLIN, GOBLIN, GOBLIN, ELITE), (room + "房3波1底层右", GOBLIN, GOBLIN, GOBLIN, ELITE),
                back=c.back("区域复活点-遭遇房3")),
        c.fight(GUARDS, "遭遇原型-房3米诺陶", (room + "房3波2高层左", SNIPER), (room + "房3波2高层右", SNIPER), (room + "房3波2高层中", GOBLIN, GOBLIN, GOBLIN))]
    c.title = CATCH
    chasm = [
        c.way(PORTAL, "遭遇传送门-离开", 6, "区域复活点-遭遇房3", lines=says((0.3, "16"))),
        c.way(PROCEED, cave + "初始狙击触发", 9, "阶段雷达-3空洞开始", lines=says((3.0, "17")), around=around("空洞原型-房1狙击0")),
        c.way(PROCEED, cave + "房1浮空石头", 9, cave + "初始狙击触发", lines=says((3.0, "20"))),
        c.way(PROCEED, cave + "房1圆柱后触发", 9, cave + "房1圆柱通道前触发", around=around(
            "空洞原型-房1狙击1", "空洞原型-房1圆柱前自爆怪1", "空洞原型-房1圆柱前自爆怪2", "空洞原型-房1狙击2", *(f"空洞原型-房1圆柱后自爆怪{n}" for n in (1, 2, 3)))),
        c.way(PROCEED, cave + "房1抵达终点", 9, cave + "房1圆柱后触发", around=around(
            (hollow + "房1终点前自爆", FANATIC, FANATIC), (hollow + "房1终点哥布林", GOBLIN, GOBLIN, GOBLIN, ELITE), (hollow + "房1终点狙击", SNIPER, SNIPER))),
        c.way(PROCEED, cave + "房2落地", 9, cave + "房1抵达终点"),
        c.way(PROCEED, cave + "房2巨大雕像", 9, cave + "房2落地", lines=says((2.0, "21"))),
        c.way(PROCEED, cave + "房3初始", 10, cave + "房2巨大雕像"),
        c.way(PROCEED, "复活点-7空洞房3平台4", 9, "复活点-5空洞房3平台2", around=around(
            (hollow + "房3空中3女妖", IMP, HARPY), (hollow + "房3空中4女妖", IMP, HARPY), "空洞原型-房3步枪米诺陶")),
        c.way(PROCEED, "复活点-8空洞房3平台5", 9, "复活点-7空洞房3平台4", around=around(
            (hollow + "房3空中5女妖", IMP, HARPY), (hollow + "房3空中6女妖", IMP, HARPY))),
        c.way(PROCEED, cave + "进入下滑房间", 9, "复活点-8空洞房3平台5", lines=says((4.0, "22"))),
        c.way(PROCEED, cave + "开始底层表演", 9, cave + "下滑至底部", people=harrow("通用npc-哈罗", (-619.0, -360.5, 742.0))),
        c.stay(PROCEED, cave + "开始底层表演", 25, *says((1.0, "23"))),
        c.fight(PROCEED, (hollow + "底层哥布林左", ELITE, GOBLIN, GOBLIN), (hollow + "底层哥布林右", ELITE, GOBLIN, GOBLIN), (hollow + "底层狙击左", SNIPER),
                (hollow + "底层狙击右", SNIPER), back=c.back(cave + "下滑至底部"), lines=says((0.3, "24")), people=[]),
        c.way(PROCEED, "空洞传送门-离开", 7, cave + "下滑至底部")]
    core = [
        c.way(PROCEED, deep + "外部空间视线", 10, "阶段雷达-4地底开始", lines=says((2.0, "28"))),
        c.way(PLATFORM, deep + "靠近屏障", 10, deep + "外部空间视线", lines=says((0.3, "29"))),
        c.way(PLATFORM, deep + "屏障前", 9, deep + "靠近屏障", lines=says((0.3, "30"))),
        c.stay(PLATFORM, deep + "屏障前", 28, *says((2.0, "31"), (8.0, "32"), (25.0, "33")))]
    c.title = ZEPHYRUS
    boss = [
        c.fight(DEFEAT, "地底原型-泽菲诺斯", back=c.back("复活点-3boss战朝向方向3"), until=OVER, cries=[(0.46, "camp_ch02_M8_33_1"), (0.3, "camp_ch02_M8_33_2")],
                help=[(0.97, around((below + "波1哥布林1", GOBLIN, GOBLIN), (below + "波1哥布林2", GOBLIN, GOBLIN), (below + "波1哥布林3", GOBLIN, GOBLIN))),
                      (0.8, around(*(f"女妖 {n}" for n in (1, 3, 4, 5)))),
                      (0.65, around((below + "波1哥布林1", GOBLIN, ELITE), (below + "波1哥布林3", GOBLIN, ELITE))),
                      (0.48, around(*((f"{below}波2自爆{n}", FANATIC) for n in (1, 2, 3, 4))))]),
        {"movie": "iec_m8_mid_new"}]
    c.title = ESCAPE
    escape = [
        c.way(FOLLOW, "穿越传送门-房0离开", 7, "复活点-2逃离阶段", lines=says((0.3, "34")), around=around(*((f"{jump}围圈{n}", IMP) for n in (2, 3, 4, 12)))),
        c.way(NEXUS, "穿越传送门-房1离开", 7, leap + "房1进入", lines=says((1.0, "35")), around=around(*((f"{jump}跳跃1女妖{n}", IMP) for n in (1, 2, 3)))),
        c.way(NEXUS, "穿越传送门-房2离开", 7, leap + "房2进入", around=around(
            *((f"{jump}跳跃2狙击氛围怪{n}", SNIPER) for n in (1, 3)), *((f"{jump}跳跃2地面氛围怪{n}", GOBLIN, GOBLIN) for n in (2, 3)))),
        c.way(NEXUS, "穿越传送门-房3离开", 7, leap + "房3进入", lines=says((1.0, "37")), around=around(*((f"{jump}跳跃3女妖{n}", IMP) for n in (1, 3, 5)))),
        c.way(NEXUS, "穿越传送门-房4离开", 7, leap + "房4进入", around=around(*((f"{jump}跳跃4女妖{n}", IMP) for n in (1, 2, 4)))),
        c.way(NEXUS, "穿越传送门-房5离开", 9, leap + "房5进入", lines=says((1.0, "38"), (5.0, "39"), (11.0, "39_1")))]
    c.title = HOME
    home = [
        c.way(OUT, leap + "山洞看到哈罗", 9, leap + "山洞地面", lines=says((1.0, "41")), people=harrow("穿越npc-红海哈罗")),
        c.way(OUT, leap + "山洞洞口", 7, leap + "山洞地面", lines=says((0.3, "42"))),
        {"movie": "iec_m8_outro_new"}]
    return canyon + statue + hall + guards + chasm + core + boss + escape + home
