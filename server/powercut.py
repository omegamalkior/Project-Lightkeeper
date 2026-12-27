"""The operation "Power Cut" (dungeon 210101, "Gauntlet: Blitz"): two rooms full of circuit breakers, and Vognos, who hides behind them.
Read off a video like fulminator.py (docs/missions.md). The way in, the result and the chest are strikes.py's."""
import courses

# Texts by their number, as in rescue.py
FACILITY = "3171306807"  # the title
DESTROY, BREAKERS, INFILTRATE, COMBATANTS, VOGNOS, BARRIER = "3460433162", "1200565254", "3900514576", "2794580947", "1561503047", "1912801026"
DREG, SHANK, EXPLODER, SNIPER, HEAVY, WRETCH, VANDAL, MARKSMAN, SERVITOR = (
    "Common_Fallen_Dreg_Pistol_Normal", "Common_Fallen_Shank_Pistol_Normal", "Common_Fallen_Shank_Exploder_Normal",
    "Common_Fallen_Shank_Sniper_Elite",
    "Common_Fallen_HeavyShank_Turret_Elite", "Common_Fallen_Wretch_Spear_Normal", "Common_Fallen_Vandal_Rifle_Elite",
    "Common_Fallen_Vandal_WireRifle_Normal", "Common_Fallen_Servitor_Default_Elite")
FIRST, SECOND = 0.66, 0.34  # so much of the bar of Vognos was left when his barrier came
BREAKER = "s4388"  # BaseModel: an energy core that hangs from the ceiling


def story(dungeon):
    """For missions.plan."""
    c = courses.Script(dungeon, FACILITY)
    if not c.things:
        return []

    def around(*groups):
        return [enemy for group in groups for enemy in c.group(*(group if isinstance(group, tuple) else (group,)))]

    def back(number):
        return c.back(f"复活点 (阶段{number})")
    room, hall, left, right = "房间1常规怪物", "房间2波次", "房间2左波次", "房间2右波次"
    gate, boss = back(4), "Boss"
    return [
        c.way(DESTROY, "房间1触发雷达", 9, "复活点 (阶段1)"),
        c.smash(BREAKERS, SHANK, BREAKER, *(f"核心0-{n}" for n in (1, 2, 3, 4)), back=back(2), around=around(
            "烧痕掠夺者0-1", "烧痕掠夺者1-3", (room + "0-1", DREG, DREG), (room + "0-2", DREG, DREG), (room + "0-3", SHANK, SHANK),
            (room + "0-5", SHANK, SHANK))),
        c.smash(BREAKERS, SHANK, BREAKER, *(f"核心1-{n}" for n in range(1, 8)), back=back(2), around=around(
            "烧痕掠夺者1-1", "烧痕掠夺者1-2", (room + "1-1", DREG, DREG), (room + "1-2", SHANK, SHANK), (room + "1-4", SHANK, SHANK),
            (room + "1-8", EXPLODER, EXPLODER),
            (room + "1-7", SNIPER))),
        c.smash(BREAKERS, SHANK, BREAKER, *(f"核心1-{n}" for n in range(8, 15)), back=back(2), around=around(
            "烧痕掠夺者1-4", (room + "2-1", DREG, DREG), (room + "2-2", SHANK, SHANK), (room + "3-1", DREG, DREG), (room + "3-2", SHANK, SHANK),
            (room + "2-8", EXPLODER, EXPLODER), (room + "3-3", SNIPER))),
        c.way(INFILTRATE, "复活点 (阶段3)", 9, "复活点 (阶段2)"),
        c.way(INFILTRATE, "复活点 (阶段4)", 9, "复活点 (阶段3)", around=around(("跳跳乐波次1", SHANK, SHANK), ("跳跳乐波次2", SHANK, SHANK))),
        c.fight(COMBATANTS, (hall + "0-1", DREG, DREG), (hall + "0-2", DREG, DREG), (hall + "0-3", SHANK, SHANK), (hall + "0-4", SHANK, SHANK),
                (hall + "0-5", VANDAL), (hall + "0-6", VANDAL), back=gate),
        c.fight(VOGNOS, boss, back=gate, until=FIRST, help=[(0.9, around((hall + "1-1", DREG, DREG), (hall + "1-2", SHANK, SHANK)))]),
        c.smash(BARRIER, SHANK, BREAKER, *(f"核心2-{n}" for n in (2, 3, 5, 6, 7, 8)), back=gate, stands=around(boss), around=around(
            "烧痕掠夺者2-1", "烧痕掠夺者2-3", "烧痕掠夺者2-5", (hall + "2-1", DREG, DREG), (hall + "2-2", SHANK, SHANK), (hall + "3-1", SERVITOR),
            (hall + "3-2", WRETCH, WRETCH),
            (left + "1-1", SHANK, SHANK), (left + "2-1", SNIPER))),
        c.fight(VOGNOS, boss, back=gate, starts=FIRST, until=SECOND, help=[
            (0.55, around((hall + "4-1", SHANK, SHANK), (hall + "4-2", DREG, DREG), (hall + "4-3", EXPLODER, EXPLODER)))]),
        c.smash(BARRIER, SHANK, BREAKER, *(f"核心3-{n}" for n in (1, 2, 4, 5, 6, 7)), back=gate, stands=around(boss), around=around(
            "烧痕掠夺者2-2", "烧痕掠夺者2-4", "烧痕掠夺者2-6", (hall + "2-4", SHANK, SHANK), (hall + "2-5", DREG, DREG), (hall + "4-4", SERVITOR),
            (hall + "4-5", HEAVY),
            (right + "1-1", SHANK, SHANK), (right + "2-1", SNIPER))),
        c.fight(VOGNOS, boss, back=gate, starts=SECOND, help=[
            (0.25, around((hall + "5-1", SHANK, SHANK), (hall + "5-2", DREG, DREG), (hall + "5-3", MARKSMAN), (hall + "5-4", EXPLODER, EXPLODER)))])]
