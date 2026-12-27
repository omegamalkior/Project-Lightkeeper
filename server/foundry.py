"""The strike "The Foundry" (dungeon 300601 and its harder forms): the Cabal make their weapons in it, and Tog'urk guards it.
Read off a video like fulminator.py (docs/missions.md). The way in, the result and the chest are strikes.py's."""
import courses

# Texts by their number, as in rescue.py
FOUNDRY = "649446965"  # the title
HEAD, DOOR, ENTRANCE, GUARDS, CORE, VENT = "2253304422", "693647348", "4057319387", "2058644699", "1683931352", "696141800"
WORKSHOP, OFFICER, PLANT, TOGURK, TROOP, STABILIZER = "498485522", "2992787553", "3044121042", "597375815", "3795453481", "3107497101"
LEGIONARY, STRONG, SHOTGUN, PHALANX, SHIELD, PSION, BEAST, CENTURION, GLADIATOR, COLOSSUS = (
    "Common_Cabal_Legionary_SlugRifle_Normal", "Common_Cabal_Legionary_SlugRifle_Elite", "Common_Cabal_Legionary_ShotGun_Normal",
    "Common_Cabal_Phalanx_SlugRifle_Normal", "Common_Cabal_Phalanx_SlugRifle_Elite", "Common_Cabal_Psion_SniperRifle_Normal",
    "Common_Cabal_WarBeast_Default_Normal", "Common_Cabal_Centurion_Bolter_Elite", "Common_Cabal_Gladiator_Cleaver_Elite",
    "Common_Cabal_Colossus_SlugLauncher_Elite")
HARDER = {"百夫长_1": "百夫长1", "百夫长_2": "百夫长2", "BOSS房掉球怪左": ("BOSS战勇士左", COLOSSUS), "BOSS房掉球怪右": ("BOSS战勇士右", COLOSSUS),
          "BOSS房掉球怪中": ("BOSS战机制中强度怪", CENTURION)}  # who stands there in 300602
RAMP = (-336.7, 264.0, -401.7)
GONE = 0.55  # so much of the bar of Tog'urk was left when his troop came
DEVICE = "s4696"  # BaseModel: the stabilizer of the fourth strike
BOMBERS = "_Colossus_", "_Centurion_"  # who leaves slag, the "bomb" of the video ("掉球怪" in the level script)


def story(dungeon):
    """For missions.plan."""
    c = courses.Script(dungeon, FOUNDRY)
    if not c.things:
        return []

    def around(*groups):
        return [enemy for group in groups for enemy in c.group(*(group if isinstance(group, tuple) else (group,)))]

    def one(name):
        return name if name in c.by else HARDER[name]

    def back(number):
        return f"复活点 (阶段){number}"
    gate, hangar, shop, power, lord = "前哨门口", "格纳库", "拼装车间", "动力中枢", "BOSS战"
    outpost = [
        c.way(HEAD, RAMP, 12, back(0)),
        c.way(DOOR, back(1), 9, back(0)),
        c.fight(ENTRANCE, ("前哨盾兵1", PHALANX, PHALANX), ("前哨盾兵2", PHALANX, PHALANX), (gate + "1", STRONG, LEGIONARY), (gate + "3", LEGIONARY),
                back=c.back(back(1))),
        c.fight(ENTRANCE, ("前哨狗", BEAST, BEAST, BEAST), (gate + "第二波1", STRONG), (gate + "第二波2", LEGIONARY), (gate + "第二波3", STRONG),
                (gate + "2", PSION), back=c.back(back(1))),
        c.fight(ENTRANCE, (gate + "第三波2", CENTURION), (gate + "第三波3", STRONG), (gate + "第三波4", STRONG), ("前哨狗1", BEAST, BEAST, BEAST, BEAST),
                back=c.back(back(1))),
        c.way(HEAD, back(2), 9, back(1)),
        c.way(HEAD, back(3), 9, back(2), around=around(("前哨内部1", PSION), ("前哨内部2", PSION), ("前哨内部3", PHALANX)))]
    cast = [
        c.fight(GUARDS, (hangar + "初始远程1", STRONG, LEGIONARY), (hangar + "初始远程2", STRONG, LEGIONARY), (hangar + "第一波1", SHOTGUN),
                (hangar + "第一波3", LEGIONARY), back=c.back(back(3))),
        c.fight(GUARDS, (hangar + "第二波1", PHALANX), (hangar + "第二波2", PHALANX), (hangar + "第二波3", STRONG), (hangar + "第二波5", STRONG),
                (hangar + "5", BEAST, BEAST), (hangar + "6", BEAST, BEAST), back=c.back(back(3))),
        c.smash(CORE, STRONG, DEVICE, hangar + "装置左1", hangar + "装置右1", back=c.back(back(3)), around=around(hangar + "掉球怪左1", hangar + "掉球怪右1"),
                slag=BOMBERS),
        c.way(VENT, hangar + "井盖", 6, back(3), sets=c.about("高温蒸汽", hangar + "井盖", 20) + c.about("上升气流", hangar + "井盖", 90)),
        c.way(HEAD, back(4), 12, back(4), sets=c.about("活塞蒸汽", "跳跳乐移动平台1", 80)),
        c.way(HEAD, back(5), 9, back(4), around=around(*((f"管道{n}", PSION) for n in (1, 2, 3, 5))))]
    works = [
        c.fight(WORKSHOP, (shop + "先锋近战右1", GLADIATOR), (shop + "狗左", BEAST, BEAST, BEAST, BEAST), (shop + "狗右", BEAST, BEAST, BEAST),
                back=c.back(back(6))),
        c.fight(OFFICER, one("百夫长_1"), one("百夫长_2"), (shop + "阵地1", STRONG), (shop + "阵地2", STRONG), (shop + "阵地5", LEGIONARY),
                (shop + "阵地6", LEGIONARY), back=c.back(back(6))),
        c.way(HEAD, "上升气流", 7, back(6), sets=c.about("上升气流", "上升气流", 20), around=around(
            (shop + "高地盾1", PHALANX, PHALANX), (shop + "高地盾3", PHALANX, PHALANX), (shop + "远程1", PSION), (shop + "远程4", PSION),
            (shop + "高地霰弹1", SHOTGUN), (shop + "补充草怪1", BEAST, BEAST), (shop + "补充草怪2", BEAST, BEAST))),
        c.way(HEAD, back(7), 9, back(6)),
        c.fight(PLANT, (power + "近战1", BEAST, BEAST, BEAST), (power + "近战2", STRONG, BEAST), (power + "近战3", STRONG, BEAST),
                (power + "出口", PHALANX, PHALANX), back=c.back(back(7))),
        c.way(HEAD, back(8), 9, back(7)),
        c.way(TOGURK, back(9), 14, back(8))]
    boss, room, last = "托格，乌尔克", "BOSS房", c.back(back(9))
    end = [
        c.fight(TOGURK, boss, back=last, until=GONE, sets=c.about("蒸汽特效", boss, 60) + c.about("上升气流", back(9), 60), help=[
            (0.9, around((room + "小怪第一波1", LEGIONARY, BEAST), (room + "小怪第一波2", LEGIONARY, BEAST))),
            (0.75, around((room + "小怪第二波1", STRONG, BEAST), (room + "小怪第二波2", PSION, BEAST)))]),
        c.fight(TROOP, (lord + "左精英1", STRONG), (lord + "左精英2", STRONG), (lord + "右精英1", STRONG), (lord + "右精英2", STRONG),
                (lord + "中精英1", CENTURION),
                (lord + "中精英3", PHALANX, PHALANX), ("刷怪笼 - 狗左", BEAST, BEAST, BEAST), ("刷怪笼 - 狗右", BEAST, BEAST, BEAST),
                back=last, stands=around(boss)),
        c.smash(STABILIZER, STRONG, DEVICE, room + "装置左", room + "装置右", room + "装置中1", back=last, stands=around(boss), around=around(
            one(room + "掉球怪左"), one(room + "掉球怪右"), one(room + "掉球怪中"), (lord + "机制中盾1", SHIELD), (lord + "机制左盾1", PHALANX),
            (lord + "机制右盾1", PHALANX)), slag=BOMBERS, bursts=c.bursts(**{
                f"{room}装置左": ("左预警特效", "左灼烧范围特效1"), f"{room}装置右": ("右预警特效", "右灼烧范围特效1"),
                f"{room}装置中1": ("中后预警特效", "中后灼烧范围特效1")})),
        c.fight(TOGURK, boss, back=last, starts=GONE, help=[
            (0.45, around((room + "小怪第三波左1", LEGIONARY, BEAST), (room + "小怪第三波右1", LEGIONARY, BEAST))),
            (0.3, around(("刷怪笼 - 霰弹左", SHOTGUN), ("刷怪笼 - 霰弹右", SHOTGUN), ("刷怪笼 - 远程左", PSION), ("刷怪笼 - 远程右", PSION)))])]
    return outpost + cast + works + end
