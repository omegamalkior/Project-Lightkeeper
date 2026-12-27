"""The mission "Mine Rescue" (dungeon 602601, level script `Saladin`): with Finnala and Saladin into a mine of the Cabal, whose people have to get
out. Read off a video like rescue.py (docs/missions.md). There the player rides to the mine, and the tank shoots at him on the way and at the
platforms. Here it waits at the end."""
import courses

MISSION = 602601
RESCUE = "3452009565"  # the title, all the way. Texts by their number, as in rescue.py
MINE, GUARDS, FORWARD, FINNALA, SALADIN, SOLDIERS, WAIT, TOGETHER, BLOCKADE, GATE, TANK = (
    "3192566938", "1123400852", "2610798584", "404536844", "3942173771", "2763016739", "2584067897", "3553531307", "4001480761", "4057542359",
    "3477078140")
LEGIONARY, SHOTGUN, VIGIL, PHALANX, CENTURION, BEAST = (
    "Common_Cabal_Legionary_SlugRifle_Normal", "Common_Cabal_Legionary_ShotGun_Normal", "Common_Cabal_Legionary_ShotGun_Elite",
    "Common_Cabal_Phalanx_SlugRifle_Normal", "Common_Cabal_Centurion_BFG_Elite", "Common_Cabal_WarBeast_Default_Normal")
FIRST, SECOND = "M7_Cabal_GoliathTank_stage1_Base", "M7_Cabal_GoliathTank_stage2_Base"  # the tank, before and after the half of its health
HALF = 0.5


def says(*lines):
    return [(wait, "camp_ch02_M7_" + name) for wait, name in lines]


def story():
    """For missions.plan."""
    c = courses.Script(MISSION, RESCUE)
    if not c.things:
        return []

    def back(number):
        return f"复活点{number}"

    def around(*groups):
        return [enemy for group in groups for enemy in c.group(*(group if isinstance(group, tuple) else (group,)))]

    def people(*names):
        return c.people("Saladin", *names)
    ride, hall, wreck, lifts, end = "据点1雷达-", "据点1-", "据点2-", "坦克段-", "据点3-"
    outside = [
        {"movie": "iec_m7_intro_new"},
        c.way(MINE, ride + "坦克表演", 14, lines=says((2.0, "1_01")), people=people("快雀菲恩娜拉")),
        c.way(MINE, ride + "坦克第二炮", 14, lines=says((0.3, "1_02"), (8.0, "1_03"))),
        c.way(MINE, ride + "坦克第三炮", 14),
        c.way(MINE, ride + "坦克离场", 14, people=[]),
        c.way(MINE, back(1), 9)]
    inside = [
        c.fight(GUARDS, "02巡逻士兵", "02巡逻士兵1", "02巡逻士兵2", "02巡逻士兵3", back=c.back(back(1))),
        c.fight(GUARDS, *(f"02下跳士兵{n}" for n in (1, 2, 3, 4)), "02_军团士兵_5", "02_军团士兵_6"),
        c.fight(GUARDS, *(f"方阵士兵_{n}" for n in (4, 5, 6)), "02盾后军团士兵", "02盾后军团士兵1", "02高台军团士兵", back=c.back(back("1.5")),
                lines=says((0.3, "1_06"), (10.0, "1_07"))),
        c.fight(GUARDS, "百夫长", (hall + "一层小怪", LEGIONARY, LEGIONARY), (hall + "二层小怪1", SHOTGUN, LEGIONARY),
                (hall + "二层小怪2", LEGIONARY, LEGIONARY), back=c.back(back(2))),
        c.fight(GUARDS, *(f"狂暴军团士兵_{n}" for n in (1, 2, 3, 4)), (hall + "二层小怪3", SHOTGUN, LEGIONARY)),
        c.way(FORWARD, back(3), 8, back(2), lines=says((5.0, "1_08"))),
        c.way(FINNALA, back(4), 9, back(3), lines=says((0.3, "1_09")), people=people("新菲恩娜拉", "难民2", "难民3", "希拉"))]
    mine = [
        c.way(SALADIN, "05雷达-到达耀钢矿", 9, back(4), lines=says((0.3, "1_10")), around=around(*(f"准备室战兽_{n}" for n in range(1, 10)))),
        c.way(SALADIN, "05雷达-到达狗洞前", 9, back(4), lines=says((3.0, "2_01"))),
        c.way(SALADIN, "05雷达-到达坠机点", 9, "05雷达-到达狗洞前", people=[], around=around("警戒者_1", "战兽", "战兽1", "战兽2")),
        c.way(SALADIN, "06雷达-到达saladin", 9, "05雷达-到达坠机点", lines=says((1.0, "2_02"))),
        c.way(SALADIN, back(5), 9, "05雷达-到达坠机点", people=people("新萨拉丁")),
        c.fight(SOLDIERS, "暴虐装甲兵_1", "06初始下跳喷子", "06初始下跳喷子1", "06初始下跳喷子2", (wreck + "初始补怪L", SHOTGUN, LEGIONARY),
                (wreck + "初始补怪R", LEGIONARY, LEGIONARY), back=c.back(back(5)), lines=says((0.3, "2_03")),
                help=[(0.6, around((wreck + "飞船补怪M", SHOTGUN, LEGIONARY, LEGIONARY))),
                      (0.3, around((wreck + "飞船补怪R", SHOTGUN, LEGIONARY, PHALANX)))]),
        c.stay(WAIT, back(5), 14, *says((0.3, "2_04")), people=people("新萨拉丁", "矿工", "06矿工2", "06矿工3", "06矿工4")),
        c.way(TOGETHER, lifts + "进入通讯对话", 8, back(5), lines=says((0.3, "2_05"))),
        c.way(FORWARD, back(6), 8, back(5), lines=says((0.3, "2_06")), people=[]),
        c.way(FORWARD, back(7), 9, back(6), lines=says((13.0, "2_07"))),
        c.way(FORWARD, lifts + "开启电梯交互物", 6, back(7), lines=says((0.3, "3_01")), around=around("辅助士兵_1"))]
    gap = [
        c.way(BLOCKADE, back(9), 9, back(8), lines=says((0.3, "3_03"), (4.0, "3_04")), around=around(
            ("坦克平台3小怪", SHOTGUN, LEGIONARY), "08平台2军团士兵")),
        c.way(BLOCKADE, back(10), 9, back(9), around=around(
            ("坦克中台1小怪", CENTURION, LEGIONARY, LEGIONARY), ("坦克平台4小怪", LEGIONARY, LEGIONARY), ("坦克平台5小怪", LEGIONARY, LEGIONARY))),
        c.way(BLOCKADE, back(11), 9, back(10), around=around(("坦克中台2小怪", LEGIONARY, LEGIONARY))),
        c.way(FORWARD, back(12), 9, back(11), lines=says((3.0, "3_05")))]
    last = [
        c.way(GATE, end + "走廊刷怪1", 9, back(12), lines=says((0.3, "4_01")), around=around(
            (end + "走廊小怪1", LEGIONARY, LEGIONARY), (end + "走廊小怪2", SHOTGUN, LEGIONARY))),
        c.way(GATE, end + "上二楼雷达", 8, back(12), around=around((end + "走廊小怪3", CENTURION, LEGIONARY, LEGIONARY))),
        c.way(GATE, end + "二层交互台", 5, back(12)),
        c.fight(TANK, (end + "坦克初始怪物L1", FIRST), back=c.back(back(13)), lines=says((0.3, "4_02"), (7.0, "4_03")), until=HALF, help=[
            (0.99, around("10围攻小怪", "10围攻小怪1", "10围攻小怪2")), (0.8, around((end + "坦克初始怪物L", VIGIL, LEGIONARY, LEGIONARY))),
            (0.65, around((end + "坦克初始怪物L", VIGIL, VIGIL)))]),
        c.fight(TANK, (end + "坦克初始怪物L1", SECOND), back=c.back(back(13)), starts=HALF, help=[
            (0.4, around((end + "坦克二阶段刷狗", BEAST, BEAST, BEAST))), (0.2, around((end + "坦克二阶段刷狗1", BEAST, BEAST, BEAST)))]),
        {"movie": "iec_m7_outro_new"}]
    return outside + inside + mine + gap + last
