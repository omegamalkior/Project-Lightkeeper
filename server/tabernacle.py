"""The last part of the raid "Gauntlet: Onslaught", "Issakis's Tabernacle" (dungeon 200301): Issakis, a Walker, and two rooms from where one sees
what he is about to do. Read off a video like fulminator.py (docs/missions.md). Six players shared the tasks there; here one does all of them."""
import courses

# Texts by their number, as in rescue.py
OPENING, RIOT, INFILTRATE, INTEL, DISCERN, TABERNACLE = "1142505571", "2808974878", "848305048", "2579764925", "2099092910", "211062060"  # the titles
ALIVE, CANNONS, BRIGAND, OVERSEERS, MINIONS, WEAK, FOCUS = (
    "355322411", "3739907040", "2780094495", "397926213", "2822460979", "4122621820", "2870226834")
DREG, SHANK, SNIPER, VANDAL, STRONG, WELDER, SERVITOR, BLADE = (
    "Common_Fallen_Dreg_Pistol_Normal", "Common_Fallen_Shank_Pistol_Normal", "Common_Fallen_Shank_Sniper_Normal", "Common_Fallen_Vandal_Rifle_Normal",
    "Common_Fallen_Vandal_Rifle_Elite", "Common_Fallen_Captain_MoltenWelder_Elite", "Common_Fallen_Servitor_Default_Elite",
    "Common_Fallen_Captain_Blade_Elite")
HALF = 0.44  # so much of the bar of Issakis was left after his first weakness
SPOT = 0.05  # so much of it is the hit on his weak spot
SPOTS = "LF", "LM", "LB", "RF", "RM", "RB", "LC", "RC", "TOP", "LT", "RT"  # MonsterWeakSpotData: those of his legs and his body
CORE = "neck"  # his energy core
CRYSTAL = "s4389"  # BaseModel: that of the crystals of the raid


def story(dungeon):
    """For missions.plan."""
    c = courses.Script(dungeon, OPENING)
    if not c.things:
        return []

    def around(*groups):
        return [enemy for group in groups for enemy in c.group(*(group if isinstance(group, tuple) else (group,)))]
    issakis, arena = "至高监狱长", c.back("开局之后的阶段复活点")

    def turn(number, side, room, brigand, boss):
        """One of the two rounds. side: the portal, room: where it leads"""
        top = 1.0 if number == 1 else HALF
        there, wave = c.back(f"{room}房间特殊复活区域"), "一二"[number - 1]
        c.title = OPENING
        crowd = [("M1_初始中场_第一轮左边1", DREG, DREG), ("M1_初始中场_第一轮右边1", DREG, DREG), ("M1_初始中场_第一轮左边2", VANDAL, VANDAL),
                 ("M1_初始中场_第一轮右边2", VANDAL, VANDAL)] if number == 1 else [
                 ("M1_初始中场_第二轮左精英", WELDER), ("M1_初始中场_第二轮右精英", WELDER), ("M3_左dreg", DREG, DREG), ("M3_右dreg", DREG, DREG)]
        steps = [c.fight(ALIVE, *crowd, ("M2_左勇士", STRONG), ("M2_右勇士", STRONG), back=arena)]
        c.title = RIOT
        steps += [
            c.fight(CANNONS, f"左侧-火箭筒队长{number}", f"右侧-火箭筒队长{number}", (f"M4_左队长小弟1-第{wave}轮", VANDAL, SHANK), (f"M4_右队长小弟1-第{wave}轮", VANDAL, SHANK),
                    (f"M4_左队长魔眼{number}", SERVITOR), (f"M4_右队长魔眼{number}", SERVITOR), back=arena),
            c.smash(ALIVE, STRONG, CRYSTAL, f"核心-左{number}", f"核心-右{number}", back=arena, around=around(
                ("M4_左填充小怪", SHANK, SHANK), ("M4_右填充小怪", SHANK, SHANK), (f"M5_跳跃期间出怪{number}", BLADE), ("M4_左sniper1", SNIPER),
                ("M4_右sniper1", SNIPER)))]
        c.title = INFILTRATE
        steps += [
            c.fight(BRIGAND, brigand, ("M6_左守卫小弟", STRONG, STRONG) if number == 1 else ("M6_右守卫小弟", STRONG, STRONG), ("M6_左地面手枪", VANDAL, VANDAL),
                    ("M6_右地面手枪", VANDAL, VANDAL), back=arena),
            c.way(BRIGAND, side, 5, "开局之后的阶段复活点")]
        c.title = INTEL
        steps += [
            c.fight(OVERSEERS, *(f"上场{room}房间监视眼0{n}" for n in (1, 2)), take=there, back=there),
            c.fight(MINIONS, boss, (f"{room}房间常驻怪-左", VANDAL, VANDAL), (f"{room}房间常驻怪-右", VANDAL, VANDAL), back=there)]
        c.title = DISCERN
        steps += [c.fight(WEAK, issakis, take=arena, back=arena, starts=top, until=top - SPOT, weak=SPOTS)]
        c.title = TABERNACLE
        return [*steps, c.fight(FOCUS, issakis, back=arena, starts=top - SPOT, core=CORE,
                                message="gt01310", **({"until": HALF} if number == 1 else {}))]
    return [
        c.way(ALIVE, "开局之后的阶段复活点", 14, "初始复活点"),
        *turn(1, "外场传送台-左", "A", "进化劫掠者_1", "O.W.E.L. 惩教副长_1"), *turn(2, "外场传送台-右", "B", "进化劫掠者_2", "O.W.E.L. 惩教副长_2")]
