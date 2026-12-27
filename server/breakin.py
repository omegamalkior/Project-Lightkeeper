"""The first part of the raid "Gauntlet: Onslaught", "Break In" (dungeon 200101): over the drawbridge into the outpost of the Eclipse Monolith.
Read off a video like fulminator.py (docs/missions.md). There six players shared the tasks; here one does all of them, one after the other."""
import courses

# Texts by their number, as in rescue.py
MONOLITH, CAPTURE, BREAKER, BARRIER, BREAKOUT = "2931382293", "319608571", "2583396080", "3018862237", "3792387158"  # the titles
HEAD, PREPARE, FEND, SERVITORS, CAPTAIN, KEY, CONSOLE = (
    "574994542", "3628662733", "3584128416", "76969456", "43374130", "1451786171", "3876427719")
BRIDGE, REMAINING, DESTROY, FINAL, DEEPER = "3676501182", "2370873734", "1936035939", "3903005453", "167678055"
DREG, WRETCH, SHANK, SNIPER, VANDAL, STRONG, OFFICER, WELDER, BLADE, HEAVY = (
    "Common_Fallen_Dreg_Pistol_Normal", "Common_Fallen_Wretch_Spear_Normal", "Common_Fallen_Shank_Pistol_Normal", "Common_Fallen_Shank_Sniper_Elite",
    "Common_Fallen_Vandal_Rifle_Normal", "Common_Fallen_Vandal_Rifle_Elite", "Common_Fallen_Captain_Rifle_Elite",
    "Common_Fallen_Captain_MoltenWelder_Elite", "Common_Fallen_Captain_Blade_Elite", "Common_Fallen_HeavyShank_Turret_Elite")
CLOSED, OPEN, KEYED = 1, 2, 4  # Status_state (UConst.SceneEntityStatus). A FilterDoor with 1 is not there, with 2 it is closed, else the key opens it
ACTIVE = "gt01102"  # MessageData: the drawbridge console is activated
CRYSTAL = "s4389"  # BaseModel: that of the crystals of the raid


def story(dungeon):
    """For missions.plan."""
    c = courses.Script(dungeon, MONOLITH)
    if not c.things:
        return []

    def around(*groups):
        return [enemy for group in groups for enemy in c.group(*(group if isinstance(group, tuple) else (group,)))]

    def back(number):
        return f"复活点 (阶段){number}"
    here, there = c.back(back(10)), c.back(back(13))
    guard = [
        c.way(HEAD, back(0), 10, "出生点"),
        c.way(HEAD, back(10), 9, back(0)),
        c.stay(PREPARE, back(10), 8, back=here),
        c.fight(FEND, ("A1初始表演怪（左）-近战", WRETCH, WRETCH, WRETCH), ("A1初始表演怪（右）-近战", WRETCH, WRETCH, WRETCH), ("A1魔眼前高台怪（左）", SNIPER, SNIPER),
                ("A1魔眼前高台怪（右）", SNIPER, SNIPER), back=here)]
    c.title = CAPTURE
    side = "本岸-祭坛魔眼"
    shore = [
        c.fight(SERVITORS, side + "（左）", side + "（右）", ("A2祭坛魔眼小怪（左）", SHANK, SHANK, SHANK), ("A2祭坛魔眼小怪（右）", SHANK, SHANK, SHANK),
                ("A2祭坛魔眼勇士（左）", OFFICER), ("A2祭坛魔眼勇士（右）", OFFICER), back=here,
                sets=c.sets(**{"祭坛-本岸左": CLOSED, "祭坛-本岸右": CLOSED, "卷帘桥": CLOSED, "扫描门-本岸": KEYED, "扫描门-对岸": KEYED})),
        c.fight(CAPTAIN, "密钥掉落队长-左（新）", "密钥掉落队长-右（新）", ("A2密钥队长小弟（左）弱", VANDAL, VANDAL), ("A2密钥队长小弟（右）弱", VANDAL, VANDAL), back=here,
                message="gt01103"),
        c.pick(KEY, "左侧密钥", back(10), message="gt01104"),
        c.way(CONSOLE, "祭坛1复活点 (特殊)", 5, back(10), around=around(("A3针对祭坛怪物（左）高压2人", WELDER, VANDAL), ("A3针对祭坛怪物（左）低压", SHANK, SHANK))),
        c.way(CONSOLE, "祭坛3复活点 (特殊)", 5, back(10), around=around(("A3针对祭坛怪物（右）高压2人", WELDER, VANDAL), ("A3针对祭坛怪物（右）低压", SHANK, SHANK)),
              message=ACTIVE, sets=c.sets(**{"祭坛-本岸左": OPEN}))]
    c.title = BARRIER
    shore += [c.way(BRIDGE, "扫描门-对岸", 8, back(10), message=ACTIVE, sets=c.sets(**{"祭坛-本岸右": OPEN, "卷帘桥": OPEN}),
                    around=around(("A4密钥后近战怪物（左）2人", BLADE, WRETCH), ("A4密钥后近战怪物（右）2人", BLADE, WRETCH)))]
    c.title = CAPTURE
    side = "对岸-祭坛魔眼"
    outpost = [
        c.fight(REMAINING, ("B1对岸门前怪", DREG, DREG, DREG), ("B1狙击怪（左）", SNIPER, SNIPER), ("B1狙击怪（右）", SNIPER, SNIPER),
                        ("B2对岸冲脸怪（左）低压", DREG, DREG, DREG),
                ("B2对岸冲脸怪（右）低压", DREG, DREG, DREG), back=there, loses=True,
                sets=c.sets(**{"祭坛-对岸左": CLOSED, "祭坛-对岸右": CLOSED, "Raid门（新）": None})),
        c.fight(SERVITORS, side + "（左）", side + "（右）", ("B3祭坛初始怪物（左侧）", VANDAL, VANDAL, STRONG),
                        ("B3祭坛初始怪物（右侧）", VANDAL, VANDAL, STRONG), back=there),
        c.way(CONSOLE, "祭坛5复活点 (特殊)", 5, back(13), around=around(("B3针对祭坛怪物（左侧）低压", SHANK, SHANK), ("B3祭坛初始怪物（左侧）Elite", WELDER))),
        c.way(CONSOLE, "祭坛4复活点 (特殊)", 5, back(13), around=around(("B3针对祭坛怪物（右侧）低压", SHANK, SHANK), ("B3祭坛初始怪物（右侧）Elite", WELDER)),
              message=ACTIVE, sets=c.sets(**{"祭坛-对岸左": OPEN}))]
    c.title = BREAKER
    outpost += [c.smash(DESTROY, OFFICER, CRYSTAL, "能量核心01", "能量核心02", "能量核心03", back=there, message=ACTIVE,
                         sets=c.sets(**{"祭坛-对岸右": OPEN}), around=around(
        "火箭筒队长（左）", "火箭筒队长（右）", ("B2中间精英2人", OFFICER, OFFICER), ("B2斜坡怪物（左侧）低压", VANDAL, VANDAL), ("B2斜坡怪物（右侧）低压", VANDAL, VANDAL)))]
    c.title = BREAKOUT
    outpost += [c.fight(FINAL, ("B4-1-结束前卡点怪（左）", STRONG, STRONG, SHANK), ("B4-1-结束前卡点怪（右）", STRONG, STRONG, SHANK), ("B4-1-结束前卡点大怪（左）", HEAVY),
                        ("B4-1-结束前卡点大怪（右）", HEAVY), ("B4-1-结束前卡点勇士（右）", OFFICER), back=there)]
    c.title = CAPTURE
    return [*guard, *shore, *outpost, c.way(DEEPER, "LV1普通宝箱", 9, back(13), sets=c.sets(**{"Raid门（新）": OPEN}))]
