"""The operation "Hack" (dungeon 210201, "Gauntlet: Blitz"): Dehlgor in the middle of three rooms. Nothing hurts him until the station strikes him,
and that takes a passcode from the terminals. Read off a video like fulminator.py (docs/missions.md). The rest is strikes.py's."""
import courses

# Texts by their number, as in rescue.py
HACK, EXPLORE, PASSCODE, CORRECT, DEFEAT, COMBATANTS, HUNT = (  # the titles
    "1305270643", "4097912527", "1952925414", "2363543142", "285299204", "3255679301", "4282888083")
FACILITY, DISCERN, ENTER, STRIKE, OPEN, UNLOCKED, DISFAVORED = (
    "2212290086", "1493085924", "561617294", "1391330944", "42117603", "2787553773", "2539456894")
ACOLYTE, STRONG, THRALL, CURSED, KNIGHT = (
    "Common_Hive_Acolyte_Shredder_Normal", "Common_Hive_Acolyte_Shredder_Elite", "Common_Hive_Thrall_Default_Normal",
    "Common_Hive_Thrall_Cursed_Normal", "Common_Hive_Knight_Boomer_Elite")
FIRST, SECOND = 0.64, 0.33  # so much of the bar of Dehlgor was left when his shield came back


def story(dungeon):
    """For missions.plan."""
    c = courses.Script(dungeon, HACK)
    if not c.things:
        return []

    def around(*groups):
        return [enemy for group in groups for enemy in c.group(*(group if isinstance(group, tuple) else (group,)))]
    boss, middle, wave = "德尔戈", c.back("复活点 (阶段1)"), "波次1/2中场刷怪"
    waits = around(boss)

    def code(turn, others):
        """The way to a room, its three terminals, and the ten seconds until the strike. turn: in which room he begins."""
        rooms = [(turn + n) % 3 + 1 for n in range(3)]
        c.title = EXPLORE
        steps = [c.way(DISCERN, f"房间{rooms[0]}开门指引", 9, "复活点 (阶段1)", stands=waits, around=around(*others))]
        c.title = PASSCODE
        for room in rooms:
            guards = (f"房间{room}骑士", f"房间{room}巫师") if turn == 0 else (f"房间{room}head巫师", f"房间{room}补怪巫师")
            steps += [
                c.way(ENTER, f"房间{room}开门指引", 7, "复活点 (阶段1)", stands=waits),
                c.enter(ENTER, [f"房间{room}显示屏背景", f"房间{room}显示屏图案"], [(f"房间{room}交互装置{n}", f"房间{room}交互屏{n}") for n in (1, 2, 3)],
                        back=c.back(f"房间{room}开门指引"), stands=waits, around=around(
                    *guards, (f"房间{room}近战怪" if room > 1 else "房间1近战刷怪笼", THRALL, THRALL, THRALL),
                    ({1: "房间1刷怪笼1", 2: "房间2刷怪笼1", 3: "房间3刷怪笼3"}[room], ACOLYTE, ACOLYTE, ACOLYTE)))]
        c.title = CORRECT
        return [*steps, c.stay(STRIKE, "复活点 (阶段1)", 10, stands=waits, back=middle)]
    first = [c.way(FACILITY, "复活点 (阶段1)", 9, "复活点 (阶段0)"), *code(0, ("仆从_1", "仆从_2", "仆从_3"))]
    c.title = DEFEAT
    first += [c.fight(OPEN, boss, back=middle, until=FIRST, help=[
        (0.9, around((wave + "左", ACOLYTE, ACOLYTE), (wave + "右", ACOLYTE, ACOLYTE), "骑士_1"))])]
    c.title = COMBATANTS
    first += [c.stay(UNLOCKED, "复活点 (阶段1)", 6, stands=waits)]
    second = code(1, ("骑士_2", "死灵", "死灵1", ("波次2中场刷怪左-近战", THRALL, THRALL, THRALL), ("波次2中场刷怪右-近战", THRALL, THRALL, THRALL)))
    c.title = DEFEAT
    second += [c.fight(OPEN, boss, back=middle, starts=FIRST, until=SECOND, help=[
        (0.55, around(("攻击Boss表演小怪左", STRONG, STRONG), ("攻击Boss表演小怪右", STRONG, STRONG), "审判官_1"))])]
    c.title = HUNT
    return [*first, *second, c.fight(DISFAVORED, boss, back=middle, starts=SECOND, help=[
        (0.3, around(("波次3后侧补怪左", ACOLYTE, ACOLYTE), ("波次3后侧补怪右", ACOLYTE, ACOLYTE), "审判官_2")),
        (0.2, around(("波次3后侧自爆怪左", CURSED, CURSED), ("波次3后侧自爆怪右", CURSED, CURSED), "进化巫师_4", "进化巫师_5"))])]
