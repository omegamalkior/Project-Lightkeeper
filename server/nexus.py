"""The strike "Nexus Interface" (dungeon 300501 and its harder forms): the Vex build a Sentinel in a world of their own, and
Zephyrus watches over it. Read off a video like fulminator.py (docs/missions.md). The way in, the result and the chest are strikes.py's."""
import courses
from courses import GONE

# Texts by their number, as in rescue.py
DATA, ANOTHER, SIMULATED, TRANSMISSION, FIREWALL, CENTRAL = (  # the titles
    "2283497817", "2160969271", "224954667", "1380588496", "2788158734", "417401434")
ONWARD, GUARDS, PORTAL, LENS, STREAM, ARM = "1833971005", "1401727159", "2019509382", "2876415737", "980480491", "1375587945"
VEX, FORWARD, SPARROW, INTERFACE, CORE, MIND, SENTINEL = (
    "3792732899", "2610798584", "1738327942", "2625755020", "990192321", "1171208692", "2549708473")
GOBLIN, FANATIC, HARPY, HOBGOBLIN, SNIPER, HYDRA, SPHINX = (
    "Common_Vex_Goblin_SlapRifle_Normal", "Common_Vex_Fanatic_SlapRifle_Normal", "Common_Vex_Harpy_LaserRifle_Normal",
    "Common_Vex_Hobgoblin_LineRifle_Normal", "Common_Vex_Hobgoblin_LineRifle_Elite", "Common_Vex_Hydra_TorchHammer_Elite",
    "Common_Vex_Sphinx_HyperBeam_Head")
MINOTAUR = "Strike3_Vex_Minotaur_SlapRifle_Elite"
SHIELD = 0.77  # so much of the bar of Zephyrus was left when he began with the Sentinel
BELTS, FANS = [f"加速带{n}" for n in (1, 3, 4, 6, 8)], [f"激光陷阱{n}" for n in (1, 2, 3)]  # in the tunnel: they speed him up; beams that turn
SEE_THROUGH, FADES = 0, 1  # the two groups of the ArtModelMgrEntity, which changes the big arm
GLASS = "s4332"  # BaseModel: the lens of the Vex


def story(dungeon):
    """For missions.plan."""
    c = courses.Script(dungeon, DATA)
    if not c.things:
        return []

    def around(*groups):
        return [enemy for group in groups for enemy in c.group(*(group if isinstance(group, tuple) else (group,)))]

    def back(number):
        return f"阶段复活点_{number}"
    ruins = [
        c.way(ONWARD, back(1), 9, back(0), around=around(("E0_M7", FANATIC), ("E0_M8", FANATIC))),
        c.way(ONWARD, back(11), 9, back(1), around=around(("E0_M1", FANATIC), ("E0_M2", FANATIC), ("E0_M3", FANATIC))),
        c.way(ONWARD, back(2), 10, back(11), around=around(("E0_M4", GOBLIN, GOBLIN), ("E0_M5", GOBLIN, GOBLIN))),
        c.fight(GUARDS, "E1_独眼巨人L", "E1_独眼巨人R", ("E1_M11", GOBLIN, GOBLIN), ("E1_M12", GOBLIN, GOBLIN), ("E1_M18", FANATIC, FANATIC),
                ("E1_M19", FANATIC, FANATIC), back=c.back(back(2)),
                help=[(0.5, around(("E1_狙击1", SNIPER), ("E1_狙击2", SNIPER), ("E1_勇士2", MINOTAUR)))]),
        c.way(PORTAL, "strike3传送", 5, back(2)),
        c.way(PORTAL, back(3), 12, back(3))]
    c.title = ANOTHER
    rift = [
        c.smash(LENS, HOBGOBLIN, GLASS, "透镜7", back=c.back(back(12)), unmarked=True, around=around(
            ("机制米诺陶1", MINOTAUR), ("机制米诺陶2", MINOTAUR), ("E1_M16", FANATIC, FANATIC), ("E1_M17", FANATIC, FANATIC))),
        c.way(STREAM, back(15), 9, back(12))]
    c.title = SIMULATED
    arm = [
        c.smash(ARM, HOBGOBLIN, GLASS, *(f"透镜{n}" for n in range(1, 7)), back=c.back(back(4)), unmarked=True,
                sets=c.sets(锁定罩特效=None), around=around(
            ("E2_九头蛇", HYDRA), "E2米诺陶L", "E2米诺陶R", ("E2_女妖1", HARPY), ("E2_女妖4", HARPY), ("E2_L1", GOBLIN, GOBLIN), ("E2_R1", GOBLIN, GOBLIN))),
        c.fight(VEX, ("新怪试验", SPHINX), ("E2_L2", GOBLIN, GOBLIN), ("E2_R2", GOBLIN, GOBLIN), ("E2_R3", GOBLIN, GOBLIN), ("E2_狙击L", HOBGOBLIN),
                ("E2_狙击R", HOBGOBLIN), back=c.back(back(4)),
                sets=c.sets(锁定罩特效=GONE, 锁定罩销毁特效=None, 场景对象管理器={"takeEffectID": SEE_THROUGH})),
        c.way(FORWARD, back(5), 9, back(4), sets=c.sets(锁定罩销毁特效=GONE, 场景对象管理器={"takeEffectID": FADES}, 数据流出=None))]
    c.title = TRANSMISSION
    ride = [c.way(SPARROW, back(6), 14, back(5), sets=c.sets(**dict.fromkeys(BELTS + FANS)))]
    c.title = FIREWALL
    wall = [
        c.fight(INTERFACE, "E3_独眼巨人", ("E3_M7", GOBLIN, GOBLIN), ("E3_M5", GOBLIN, GOBLIN), ("E3_高等哥布林", GOBLIN, GOBLIN), ("E3_M0", FANATIC, FANATIC),
                back=c.back(back(6))),
        c.fight(INTERFACE, "E3_独眼巨人1", "E3_独眼巨人3", ("E3_M4", GOBLIN, GOBLIN), ("E3_勇士", GOBLIN, GOBLIN), ("E3_勇士1", HOBGOBLIN, HOBGOBLIN),
                back=c.back(back(8))),
        c.way(CORE, "小火23", 10, "小火21尾王前"),
        c.way(CORE, back(9), 14, "小火25")]
    c.title = CENTRAL
    boss, last = "Boss1", c.back(back(9))
    core = [
        c.fight(MIND, boss, back=last, until=SHIELD),
        c.smash(SENTINEL, HOBGOBLIN, GLASS, *(f"透镜E4{n}" for n in range(1, 6)), back=last, unmarked=True, sets=c.sets(Boss锁定特效=None),
                stands=around(boss), around=around(
            "E4_独眼巨人1", ("E4_M9", GOBLIN, GOBLIN), ("E4_M10", GOBLIN, GOBLIN), ("E4_女妖1", FANATIC)), waves=[
                (10, around("Boss米诺陶1", ("E4_M1", GOBLIN, GOBLIN), ("E4_M2", GOBLIN), ("E4_女妖4", FANATIC))),
                (22, around("E4_独眼巨人2", "Boss米诺陶2", ("E4_M3", GOBLIN, GOBLIN), ("E4_M4", GOBLIN, GOBLIN)))]),
        c.fight(MIND, boss, back=last, starts=SHIELD, sets=c.sets(Boss锁定特效=GONE, Boss锁定特效1=None), help=[
            (0.6, around(("E4_M5", GOBLIN, GOBLIN), ("E4_M6", GOBLIN, GOBLIN))),
            (0.35, around(("E4_M32", GOBLIN, GOBLIN), ("E4_M42", GOBLIN, GOBLIN)))])]
    return ruins + rift + arm + ride + wall + core
