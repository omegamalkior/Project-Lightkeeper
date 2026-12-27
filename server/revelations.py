"""The mission "Revelations" (dungeon 602001, level script `M4`): under the Icy Lake Wolf finds Ikora, and she goes through the portal of Ir Anuk.
Read off a video like rescue.py (docs/missions.md): the goals, what one hears and when, and the parts of the fight. How many enemies a group
has is counted on the pictures, so that all of them together are about as many as DungeonMonstersData says."""
import courses

MISSION = 602001
# Texts by their number, as in rescue.py
RENDEZVOUS, ASSIST, BREACH, CHASM, SHOWDOWN, DENIED = "1317803114", "1712685648", "4088084969", "711986897", "3565464724", "1764037699"  # titles
DEEPER, FORWARD, ALIENS, CLUES, SEARCH, HELP, SHADOW = (
    "3730569260", "2610798584", "2202776829", "1423939869", "3901678349", "889439998", "3467752484")
PLANE, JUMP, ENTER, STATION, PURSUE, SPAWN, FIND, LEAVE, WRECKAGE = (
    "3187399930", "366136821", "1094587138", "4030833202", "2438475816", "2381432725", "2421587915", "3945918645", "3738128839")
FORTH, BRIDGE, STRANGE, HUNT, CLONES, FIGHT, RUNE, ESCAPE = (
    "3618305686", "1760344722", "217996397", "1150309939", "3925791440", "1766229992", "3584226519", "4003079449")
THRALL, CURSED, ACOLYTE, STRONG, OGRE = (
    "Common_Hive_Thrall_Default_Normal", "Common_Hive_Thrall_Cursed_Normal", "Common_Hive_Acolyte_Shredder_Normal",
    "Common_Hive_Acolyte_Shredder_Elite", "Common_Hive_Ogre_Default_Head")


def says(*lines):
    return [(wait, "camp_ch01_M4_" + name) for wait, name in lines]


def story():
    """For missions.plan."""
    c = courses.Script(MISSION, RENDEZVOUS)
    if not c.things:
        return []

    def back(number):
        """The name of a checkpoint: they have a number, and in brackets what is there."""
        return next(name for name in c.by if name and name.startswith(f"阶段复活点{number:02}"))

    def around(kind, number, *names):
        return [enemy for name in names for enemy in c.group(name, *[kind] * number)]
    cave = [
        {"movie": "iec_m4_intro_new"},
        c.way(DEEPER, "【冰洞】台词雷达2", 10, "出生点", lines=says((0.5, "01"))),
        c.way(FORWARD, "冰墙射击雷达", 10, lines=says((0.1, "03"), (6.0, "05"))),
        c.way(FORWARD, "初见祈祷怪物触发器", 9, back(22)),
        c.fight(ALIENS, *(f"冰湖吃尸体怨魂{n}" for n in (1, 2, 3, 4)), *((f"冰层爬出{n}", THRALL, THRALL) for n in (1, 2, 3)), back=c.back(back(1)),
                lines=says((1.0, "02"), (9.0, "39"))),
        c.way(CLUES, "石桥前雷达2", 9, lines=says((11.0, "06")), around=around(THRALL, 2, "静止跑出1", "静止跑出2", "尸体后第二波1", "尸体后第二波2")),
        c.fight(ALIENS, "冰洞巡逻骑士", ("冰洞台阶1", THRALL, THRALL), ("冰洞台阶2", THRALL, THRALL), back=c.back(back(2)), lines=says((2.0, "40"))),
        c.way(SEARCH, back(3), 9, lines=says((0.2, "34"), (6.0, "20"))),
        c.way(SEARCH, "BOSS门前雷达", 12, back(3), lines=says((8.0, "19")), around=around(THRALL, 3, "BOSS门前近战1", "BOSS门前近战2"),
              people=c.people("M4", "艾可拉")),
        c.fight(HELP, ("BOSS冲锋小怪第一批1", THRALL, THRALL), ("BOSS冲锋小怪第一批2", THRALL, THRALL), ("BOSS冲锋小怪第一批3", THRALL, THRALL),
                back=c.back(back(4)), lines=says((0.3, "07"), (8.0, "18"), (14.0, "24"))),
        c.fight(HELP, ("BOSS冲锋小怪第二批1", THRALL, THRALL, THRALL), *(f"冰湖侍僧{n}" for n in (1, 2, 3, 4)), lines=says((1.5, "31")))]
    c.title = ASSIST
    portal = [
        c.fight(SHADOW, "冰洞伊尔·阿努克", back=c.back(back(4)), lines=says((0.3, "30"), (4.0, "51")), until=0.64,
                help=[(0.9, around(CURSED, 2, "BOSS自爆小怪第一批1")), (0.78, around(CURSED, 2, "BOSS自爆小怪第三批2"))]),
        {"movie": "iec_m4_mid_new"},
        {"movie": "iec_m4_jsc_intro", "take": c.back(back(5)), "people": []}]
    c.title = BREACH
    station = [
        c.way(PLANE, "【上维】第一个台词雷达", 12, back(5), lines=says((6.0, "53"))),
        c.way(JUMP, "跳跃教学雷达1", 9, back(5), lines=says((3.0, "09"), (9.0, "10"))),
        c.way(JUMP, "上维第一个雷达", 10, back(6)),
        c.way(JUMP, "【上维】车站口雷达", 10, back(6)),
        c.fight(ENTER, *(f"教学奴仆{n}" for n in (1, 2, 3, 4, 5)), back=c.back(back(7)), lines=says((9.0, "36"))),
        c.way(STATION, "车站入口雷达", 8, back(7), lines=says((3.0, "45"))),
        c.way(PURSUE, "【上维】车站内台词雷达", 7, back(7), around=around(THRALL, 2, "一楼右房近战", "一楼右房近战1", "一楼左房近战1") + around(
            ACOLYTE, 1, "车站广场射击1", "车站广场射击2")),
        c.fight(SPAWN, ("虫瘤", OGRE), ("车站虫瘤远程1", ACOLYTE, ACOLYTE), ("车站虫瘤远程2", ACOLYTE, ACOLYTE), back=c.back(back(8)), lines=says((0.5, "42"))),
        c.way(FIND, "车站窗口雷达", 8, back(9)),
        c.way(LEAVE, "【上维】复活点10刷新雷达", 9, back(9), lines=says((3.0, "12")), around=around(ACOLYTE, 2, "车站顶楼射击怪2")),
        c.way(WRECKAGE, back(11), 9, back(10)),
        c.way(WRECKAGE, back(12), 10, back(11), lines=says((2.0, "14")), around=around(CURSED, 2, "桥前祈祷1", "桥前祈祷2"))]
    c.title = CHASM
    bridge = [
        c.fight(FORTH, ("桥前左冲锋", THRALL, THRALL, THRALL), ("桥前右冲锋", THRALL, THRALL, THRALL), ("紫子弹坚韧仆从", STRONG), back=c.back(back(12))),
        c.way(FORTH, back(13), 8, back(12)),
        c.way(BRIDGE, "桥上雷达", 9, back(13), lines=says((0.5, "46")))]
    c.title = SHOWDOWN
    boss = [
        c.fight(STRANGE, "伊尔·阿努克1", back=c.back(back(14)), lines=says((1.0, "15"), (7.0, "16")), until=0.7,
                help=[(0.97, around(THRALL, 2, "桥后近战1", "桥后近战2") + around(ACOLYTE, 2, "桥后远程1", "桥后远程2")),
                      (0.85, around(ACOLYTE, 2, "桥后远程3", "桥后远程4"))]),
        c.way(HUNT, back(16), 9, back(15), lines=says((5.0, "28"))),
        c.way(HUNT, back(17), 9, back(16), around=around(THRALL, 3, "花园冲锋前1", "花园冲锋前2") + around(CURSED, 2, "花园冲锋前3", "花园冲锋前4")),
        c.fight(HUNT, "伊尔·阿努克2", back=c.back(back(17)), starts=0.66, until=0.5, help=[
            (0.65, around(THRALL, 2, "花园冲锋后1", "花园冲锋后2", "花园冲锋后3") + around(CURSED, 1, "花园冲锋后4", "花园冲锋后5", "花园冲锋后6"))]),
        c.way(HUNT, back(19), 9, back(18), lines=says((3.0, "38"), (9.0, "41"))),
        c.fight(CLONES, "伊尔·阿努克的分身4", ("花园近战1", THRALL, THRALL, THRALL), ("花园骑士4", ACOLYTE, ACOLYTE), back=c.back(back(19)), lines=says((0.3, "35"))),
        c.fight(CLONES, "伊尔·阿努克的分身5", ("花园近战2", THRALL, THRALL, THRALL), ("花园骑士3", ACOLYTE, ACOLYTE), lines=says((3.0, "29"))),
        c.fight(FIGHT, "伊尔·阿努克3", starts=0.5, until=0.12, lines=says((1.0, "33")), help=[(0.45, around(ACOLYTE, 2, "花园骑士1", "花园骑士2"))]),
        c.fight(HUNT, "伊尔·阿努克4", starts=0.12)]
    c.title = DENIED
    end = [
        c.way(RUNE, "【上维】符文印记雷达", 6, back(19), lines=says((0.5, "22"), (8.0, "43"))),
        {"movie": "iec_m4_ikoravschaoling"},
        c.way(ESCAPE, "【上维】炮击雷达", 9, back(20), lines=says((0.3, "27"))),
        c.way(ESCAPE, "【上维】炸桥雷达", 9, back(20), lines=says((0.3, "26"))),
        c.way(ESCAPE, "【上维】炸桥雷达1", 9, "【上维】炸桥雷达"),
        c.way(ESCAPE, "逃生雷达", 9, "【上维】炸桥雷达1"),
        {"movie": "iec_m4_outro_new"}]
    return cave + portal + station + bridge + boss + end
