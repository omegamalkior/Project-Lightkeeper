"""The first half of the mission "Trespassers" (dungeon 601801, level script `Chase_indoors`): Radegast and Wolf fetch the quantum tuner out of a
factory that the Fallen hold. Read off a video like rescue.py (docs/missions.md). The other half, the ride on the Sparrow, is dungeon 601601."""
import courses

MISSION = 601801
# Texts by their number, as in rescue.py
ENTRY, INTO, CONTROL, DEEPER, HUB, UNLOCK, RECAPTURE, ESCAPE = (  # the titles
    "2212290086", "957046732", "4209020751", "3822934223", "2199782712", "684850260", "1695600151", "2770024687")
FOLLOW, VENTURE, ROOM, SCAN, HEAD, GUARDS, RELEASE, DEFEND, TAKE, OUT = (
    "1385476905", "357580293", "142143700", "99287595", "3786557656", "3846423862", "1772285773", "4226966498", "3155354409", "506313685")
DREG, WRETCH, VANDAL, STRONG, MARKSMAN, SERVITOR, MARAUDER, BLADE, CAPTAIN = (
    "Common_Fallen_Dreg_Pistol_Normal", "Common_Fallen_Wretch_Spear_Normal", "Common_Fallen_Vandal_Rifle_Normal",
    "Common_Fallen_Vandal_Rifle_Elite", "Common_Fallen_Vandal_WireRifle_Normal", "Common_Fallen_Servitor_Default_Elite",
    "Common_Fallen_Marauder_Blade_Normal", "Common_Fallen_Marauder_Blade_Elite", "Common_Fallen_Captain_Blade_Elite")


def says(*lines):
    return [(wait, "camp_ch01_M6_" + name) for wait, name in lines]


def story():
    """For missions.plan."""
    c = courses.Script(MISSION, ENTRY)
    if not c.things:
        return []

    def back(number):
        return f"复活点{number}"

    def around(*groups):
        return [enemy for group in groups for enemy in c.group(*group)]
    room, push, hub, flee = "控制室刷怪-", "推进刷怪-", "中枢刷怪-", "逃离雷达-"
    x, y, z = c.spot(back(2))
    start = [
        {"movie": "iec_m6_intro_new", "people": c.people("Chase_indoors", "瑞德加斯_2")},
        c.way(FOLLOW, back(2), 8, back(1), people=c.people("Chase_indoors", ("瑞德加斯_2", (x + 3, y, z + 3)))),
        {"chat": "camp_ch01_M6_104", "quest": ENTRY}]
    c.title = INTO
    ice = [
        c.way(VENTURE, back(3), 8, back(2)),
        c.way(VENTURE, back(4), 9, back(3), lines=says((1.0, "105"), (8.0, "1051"))),
        c.way(VENTURE, back(5), 9, back(4), lines=says((6.0, "106"), (22.0, "1061")), around=around(
            ("冰窟-大门dreg1", DREG, DREG), ("冰窟-大门dreg2", DREG, DREG), ("冰窟-大门狙击", STRONG, STRONG)))]
    c.title = CONTROL
    control = [
        c.fight(ROOM, "控制室原型-面板队长", (room + "波1wretch左", WRETCH, WRETCH), (room + "波1wretch右", WRETCH, WRETCH), back=c.back(back(5)),
                lines=says((0.3, "107"))),
        c.fight(ROOM, (room + "面板队长", STRONG, STRONG), (room + "波2dreg左", DREG, DREG), (room + "波2dreg右", DREG, DREG),
                (room + "波2狙击左", MARKSMAN), (room + "波2狙击右", MARKSMAN)),
        c.way(SCAN, "控制室交互物-窗台", 4, back(5), lines=says((0.3, "108"))),
        {"movie": "iec_m6_mid01_new"}]
    c.title = DEEPER
    deeper = [
        c.way(HEAD, back(6), 8, back(5), lines=says((0.5, "110"))),
        c.way(HEAD, back(7), 9, back(6)),
        c.way(HEAD, back(8), 9, back(7), around=around((push + "楼梯vandal", VANDAL, VANDAL))),
        c.way(HEAD, back(9), 9, back(8)),
        c.way(HEAD, back(10), 9, back(9), around=around((push + "二楼枪兵", WRETCH, WRETCH, WRETCH))),
        c.way(HEAD, back(11), 9, back(10), around=around((push + "二楼魔眼", SERVITOR, SERVITOR), (push + "二楼填充", STRONG),
                                                       (push + "二楼狙击左", MARKSMAN), (push + "二楼狙击右", MARKSMAN))),
        c.way(HEAD, back(12), 9, back(11), lines=says((2.0, "1103"))),
        c.way(HEAD, "复活点-存盘使用", 8, back(12), lines=says((4.0, "111"))),
        c.way(HEAD, back(13), 8, "复活点-存盘使用")]
    c.title = HUB
    fight = [c.fight(GUARDS, (hub + "初始dreg", DREG, DREG), (hub + "初始vandal", STRONG), back=c.back(back(13)), lines=says((0.3, "03")))]
    c.title = UNLOCK
    tuner = [
        c.way(RELEASE, back(15), 6, back(14), lines=says((0.3, "112"))),
        c.fight(DEFEND, (hub + "近战左1", MARAUDER, WRETCH), (hub + "近战右1", MARAUDER, WRETCH), (hub + "dreg左出", DREG, DREG), back=c.back(back(15)),
                lines=says((1.0, "114"), (10.0, "113"))),
        c.fight(DEFEND, (hub + "近战左2", MARAUDER, BLADE), (hub + "近战右2", MARAUDER, WRETCH), (hub + "dreg右出", DREG, DREG), lines=says((3.0, "01"))),
        c.fight(DEFEND, (hub + "近战队长", CAPTAIN), (hub + "霰弹队长", BLADE), (hub + "高台狙击", MARKSMAN), lines=says((2.0, "115")))]
    c.title = RECAPTURE
    taken = [
        c.stay(TAKE, "中枢交互物-球1", 19, *says((0.3, "16"), (10.0, "116"))),
        {"movie": "iec_m6_bossintro_new", "take": c.back(back(15))}]
    c.title = ESCAPE
    escape = [
        c.way(OUT, flee + "瑞德加斯开门", 7, back(15), lines=says((1.0, "119"))),
        c.way(OUT, flee + "跳跃引导", 8, flee + "关门"),
        c.way(OUT, flee + "房1出口", 8, flee + "跳跃引导"),
        c.way(OUT, flee + "房2中段", 8, flee + "房1出口", lines=says((0.3, "12")), around=around(("逃离-劫匪1", MARAUDER, MARAUDER))),
        c.way(OUT, flee + "房2出口", 8, flee + "房2中段", lines=says((1.0, "121"))),
        c.way(OUT, flee + "房3出口", 9, flee + "房2出口"),
        c.way(OUT, flee + "房4二楼", 8, flee + "房3出口", lines=says((0.3, "120")), around=around(("逃离-劫匪2", MARAUDER, MARAUDER))),
        c.way(OUT, flee + "房4火坑", 8, flee + "房4二楼", lines=says((0.3, "09"))),
        c.way(OUT, flee + "房5出口", 8, flee + "房4出口", lines=says((0.3, "118"))),
        {"movie": "iec_m6_mid002_new"}]
    return start + ice + control + deeper + fight + tuner + taken + escape
