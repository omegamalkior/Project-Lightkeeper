"""The operation "Lift Chase" (dungeon 210301, "Gauntlet: Blitz"): up a shaft after Kalviks, floor by floor, with power cells for the elevator.
Read off a video like fulminator.py (docs/missions.md). The way in, the result and the chest are strikes.py's."""
import courses

# Texts by their number, as in rescue.py
UPWARD, FIRST, HUNT, AGAIN, LAST = "3478071673", "2391402373", "4245365968", "1776838990", "3746799031"  # the titles
ACTIVATE, KALVIKS, CELL, PROWLER, SEARCH, CHASE = "192474804", "2692521890", "3731207866", "2785835973", "3849258649", "1351454497"
DREG, VANDAL, CAPTAIN, SHANK, HEAVY, SNIPER, WRETCH = (
    "Common_Fallen_Dreg_Pistol_Normal", "Common_Fallen_Vandal_Rifle_Normal", "Common_Fallen_Captain_Rifle_Elite", "Common_Fallen_Shank_Pistol_Normal",
    "Common_Fallen_Shank_Pistol_Elite", "Common_Fallen_Shank_Sniper_Elite", "Common_Fallen_Wretch_Spear_Normal")
BOSS = "Gp_Stair_Captain_Blaster_Boss"
LIVE = 2  # Status_state (UConst.SceneEntityStatus) of the high-voltage lines
RISES = "gp03001"  # MessageData: the elevator starts
ONCE, TWICE = 0.82, 0.5  # so much of the bar of Kalviks was left when he fled


def story(dungeon):
    """For missions.plan."""
    c = courses.Script(dungeon, UPWARD)
    if not c.things:
        return []

    def around(*groups):
        return [enemy for group in groups for enemy in c.group(*(group if isinstance(group, tuple) else (group,)))]

    def back(number):
        return f"复活点 (阶段){number}"
    one, two, three = "1楼波次", "2楼波次", "3楼波次"
    start = [
        c.way(ACTIVATE, "开场交互物", 4, "出生点"),
        c.way(ACTIVATE, back(1), 9, "出生点")]
    c.title = FIRST
    start += [c.fight(KALVIKS, "Boss一楼", back=c.back(back(1)), until=ONCE, help=[
        (0.97, around(*(f"堕落者枪兵_{n}" for n in range(1, 9)))), (0.9, around(*(f"F1炸蛛1-{n}" for n in range(1, 7))))])]
    c.title = HUNT
    cells = [
        c.fetch(CELL, "屏障电池1-1", back(3), around=around(
            (one + "1-1", CAPTAIN), (one + "1-2", VANDAL, VANDAL), (one + "1-3", VANDAL), "1楼爆炸蜘蛛1", "1楼爆炸蜘蛛2", (one + "2-1", DREG, DREG)),
                sets=c.sets(**{f"电流墙1-{n}": LIVE for n in (1, 2, 3)})),
        c.way(CELL, "充能装置1-1", 5, back(2), brings=True, around=around((one + "3-1", DREG, DREG), (one + "3-2", VANDAL, VANDAL), "强化魔眼_5")),
        c.fetch(CELL, "屏障电池1-2", back(3), around=around(
            (one + "2-2", DREG, VANDAL), (one + "2-3", DREG, VANDAL), "F1炸蛛2-1", "F1炸蛛2-2", "F1炸蛛2-4", "F1炸蛛2-5")),
        c.way(CELL, "充能装置1-1", 5, back(2), brings=True, around=around(
            (one + "4-1", DREG, VANDAL), (one + "4-2", DREG, VANDAL), (one + "4-3", VANDAL, CAPTAIN))),
        c.way(PROWLER, back(4), 9, back(3), message=RISES, around=around(
            *((f"电梯波次1-{n}", VANDAL) for n in (1, 2, 6)), *((f"电梯波次1-{n}", DREG, VANDAL) for n in (3, 4, 7, 9))))]
    c.title = AGAIN
    engine = [
        c.fight(SEARCH, "Boss二楼", back=c.back(back(4)), starts=ONCE, until=TWICE, sets=c.sets(**{"电流墙2-2": LIVE}), help=[
            (0.8, around(*(f"劫匪_{n}" for n in range(1, 9)))), (0.65, around(*(f"F2炸蛛1-{n}" for n in range(1, 5))))])]
    c.title = HUNT
    for number, guard, waves in ((1, "强化魔眼_1", ("1-1", "2-4", "2-7")), (2, "强化魔眼_2", ("1-2", "2-6", "2-9")), (3, "强化魔眼_3", ("2-1", "2-5", "2-8"))):
        engine += [
            c.fetch(CELL, f"屏障电池2-{number}", back(5 if number == 3 else 6), around=around(guard, *((two + name, DREG, VANDAL) for name in waves))),
            c.way(CELL, "充能装置2-1", 5, back(6), brings=True, around=around(
                (f"{two}4-{number}", SHANK, WRETCH), (f"{two}3-{number + 3}", SHANK, VANDAL)))]
    engine += [c.way(CHASE, back(7), 9, back(6), message=RISES, around=around(("电梯波次1-1", HEAVY), ("电梯波次1-2", SNIPER)))]
    c.title = LAST
    return [*start, *cells, *engine, c.fight(KALVIKS, (three + "1-4", BOSS), back=c.back(back(7)), starts=TWICE, help=[
        (0.45, around(*(f"F3炸蛛1-{n}" for n in range(1, 7)))), (0.35, around((three + "1-3", SNIPER, SHANK), (three + "1-6", SNIPER, SHANK))),
        (0.2, around((three + "2-1", SNIPER, VANDAL), (three + "2-2", SNIPER, VANDAL)))])]
