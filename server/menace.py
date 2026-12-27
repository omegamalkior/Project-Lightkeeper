"""The second part of the raid "Gauntlet: Onslaught", "The Menace Above" (dungeon 200201): power cells for the elevator, out of two control rooms.
Read off a video like fulminator.py (docs/missions.md). There six players shared the tasks; here one does all of them, one after the other."""
import courses

# Texts by their number, as in rescue.py
GATE, CHARGE, FIND, UNLOCK, OBSERVE, CANNON, BREAKER, COLLECT, ESCAPE, BARRIER, TELEPORT = (  # the titles
    "4170499157", "1590198711", "1081676621", "3387103482", "2617212421", "3573712949", "2583396080", "897456261", "2770024687", "3098206225",
    "3355083238")
PASSCODE, LINES, PORTAL, AGAIN, FEND, SURVEILLANT, CORRECT, VANDALS, OPEN, CELL, EXIT, OUT, INSERT = (
    "3967343121", "686348311", "781598584", "2813122921", "3584128416", "768163015", "885851161", "1857067533", "1936035939", "1321667847",
    "367728323",
    "1102263866", "275088426")
DREG, WRETCH, SHANK, EXPLODER, SNIPER, VANDAL, STRONG, OFFICER, WELDER, BLADE, HEAVY = (
    "Common_Fallen_Dreg_Pistol_Normal", "Common_Fallen_Wretch_Spear_Normal", "Common_Fallen_Shank_Pistol_Normal",
    "Common_Fallen_Shank_Exploder_Normal",
    "Common_Fallen_Shank_Sniper_Elite", "Common_Fallen_Vandal_Rifle_Normal", "Common_Fallen_Vandal_Rifle_Elite", "Common_Fallen_Captain_Rifle_Elite",
    "Common_Fallen_Captain_MoltenWelder_Elite", "Common_Fallen_Captain_Blade_Elite", "Common_Fallen_HeavyShank_Turret_Elite")
DEAD, LIVE = 1, 2  # Status_state (UConst.SceneEntityStatus) of the high-voltage lines
CRYSTAL = "s4389"  # BaseModel: that of the crystals of the raid


def story(dungeon):
    """For missions.plan."""
    c = courses.Script(dungeon, GATE)
    if not c.things:
        return []

    def around(*groups):
        return [enemy for group in groups for enemy in c.group(*(group if isinstance(group, tuple) else (group,)))]

    def back(number):
        return f"教学复活点 (阶段{number})"
    middle = c.back(back(3))

    def room(r, text, portal, near, sides):
        """A control room, from the way in to the way out with its power cell. near: who is at the portal"""
        hall, end, cell = f"{r}大厅-火箭筒队长", f"{r}关底", c.back(f"{r}囚室电池罩复活点")
        c.title = FIND
        steps = [c.way(text, portal, 6, back(3), around=around(*near))]
        c.title = UNLOCK
        steps += [
            c.fight(FEND, (f"{r}4房精英小弟-左", VANDAL, VANDAL), (f"{r}4房精英小弟-右", VANDAL, VANDAL), (f"{r}5循环怪-左", DREG, DREG), (f"{r}5循环怪-右", DREG, DREG),
                    take=cell, back=cell),
            c.fight(SURVEILLANT, f"{r}囚室魔眼", (f"{r}4房精英", WELDER), (f"{r}2左侧中央", SHANK, SHANK), (f"{r}2右侧中央", SHANK, SHANK), back=cell)]
        c.title = OBSERVE
        steps += [c.enter(CORRECT, [f"{r}房图案-背景", f"{r}房图案-图案"], [(f"{r}囚室交互装置{n}", f"{r}囚室交互屏{n}") for n in (1, 2, 3, 4)], True,
                          back=cell, message="gt01219")]
        c.title = CANNON
        steps += [c.fight(VANDALS, hall + "左（NEW）", hall + "右（NEW）", (f"{r}火箭筒队长小弟-左", DREG, DREG), (f"{r}火箭筒队长小弟-右", DREG, DREG), back=cell,
                          message={"A": "gt01203", "B": "gt01204"}[r])]
        c.title = BREAKER
        steps += [c.smash(OPEN, STRONG, CRYSTAL, *(f"{r}1{side}-能量核心{n}" for side in "左右" for n in (1, 2)), back=cell)]
        c.title = COLLECT
        steps += [c.fetch(CELL, f"{r}囚室电池", f"{r}囚室电池罩复活点", message="gt01208",
                          sets=c.sets(**{f"{r}房间电网{side}{n}": LIVE for side in "左右" for n in (1, 2, 3)}, **{f"{r}房间关底电网": LIVE}))]
        c.title = ESCAPE
        steps += [
            c.way(EXIT, sides[0], 8, f"{r}囚室复活点 (特殊)左1-2", brings=True, around=around(
                (f"2-{r}左通道近战1", WRETCH, WRETCH, WRETCH), (f"2-{r}左通道远程2", VANDAL, VANDAL))),
            c.way(EXIT, sides[1], 9, f"{r}囚室复活点 (特殊)左2-1", brings=True, around=around((sides[2], BLADE), (sides[3], SNIPER),
                        (f"2-{r}左通道自爆5", EXPLODER, EXPLODER))),
            c.way(EXIT, end + "房间雷达", 9, f"{r}囚室复活点 (特殊)左3-1", brings=True)]
        c.title = BARRIER
        last = c.back(f"{r}囚室复活点 (特殊)4-1")
        steps += [
            c.fight(VANDALS, end + "-火箭筒队长左（NEW）", end + "-火箭筒队长右（NEW）", (f"关底{r}6火箭筒队长小弟-左", STRONG), (f"关底{r}6火箭筒队长小弟-右", STRONG),
                    (f"关底{r}1手枪兵-左", DREG, DREG), (f"关底{r}1手枪兵-右", DREG, DREG), (f"关底{r}1勇士波次", HEAVY), back=last),
            c.smash(OPEN, STRONG, CRYSTAL, end + "-能量核心1", end + "-能量核心2", back=last)]
        c.title = TELEPORT
        steps += [c.way(OUT, f"{r}房间关底传送雷达（NEW）", 6, f"{r}囚室复活点 (特殊)4-1", message="gt01215",
                        sets=c.sets(**{f"{r}房间关底电网": DEAD}))]
        c.title = CHARGE
        turn = "一" if r == "A" else "二"
        return [*steps, c.way(INSERT, "充能装置", 6, back(3), take=middle, around=around(
            (f"Z4-{r}囚室抱电池阻挠怪1-第{turn}轮", VANDAL, VANDAL), (f"Z4-{r}囚室抱电池阻挠怪2-第{turn}轮", BLADE, WRETCH), ("初始塞球区域怪", DREG, DREG)))]
    start = [
        c.way(PASSCODE, back(1), 9, back(0)),
        c.enter(PASSCODE, ["教学图案-背景", "教学图案-图案"], [(f"教学交互装置{n}", f"教学交互屏{n}") for n in (1, 2, 3, 4)], True, back=c.back(back(1)))]
    c.title = CHARGE
    start += [
        c.fetch(LINES, "教学电池1", back(1), message="gt01205", sets=c.sets(教学电网=LIVE)),
        c.way(LINES, back(2), 9, back(1), brings=True, around=around(("通道小飞机", SHANK, SHANK))),
        c.way(LINES, back(3), 14, back(2), brings=True)]
    first = room("A", PORTAL, "中场左侧传送台-初始", ("中场显示屏魔眼-左", ("Z1-关卡开启怪物-左侧传送台1", VANDAL, VANDAL), ("Z1-关卡开启怪物-左侧传送台2", DREG, DREG)),
                 ("A左通道雷达2", "AL左通道后雷达4", "2-A左通道精英3", "2-A左通道狙击4"))
    second = room("B", AGAIN, "中场右侧传送台-初始", ("中场显示屏魔眼-右", ("第一轮完成之后右侧精英", OFFICER), ("第一轮完成后小怪右近战", WRETCH, WRETCH), ("右侧魔眼小弟", SHANK, SHANK)),
                  ("B左通道雷达2", "BL左通道后雷达", "2-B左通道精英怪3", "2-B左通道狙击怪4"))
    return [*start, *first, *second, c.stay(INSERT, "中央电梯开关", 4, message="gt01216"),
            c.way(INSERT, "通关复活点 (阶段4)", 14, "通关复活点 (阶段4)", take=c.back("通关复活点 (阶段4)"))]
