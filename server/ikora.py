"""The mission in the fourth quest of Ikora, "Conspiracy" (20805, dungeon 604201), as it was recorded (docs/quests.md): her Phoenix leads the
player over stones above the void, and on tomb ships, to three altars. At each he fights and then looks at the runes.

The places are those of the client's level script `Ikora_Quest03_AR`, by name; who comes is in seen.py. What a step can have
is in courses.py."""
import courses

MISSION = 604201
TEXT = "TID_ETS_Ikora_Quest03_AR_NOD.{}.Data.nodeDesc"
TITLE = "TID_ReusableTerms_O"
PHOENIX, FOLLOW, LEAP, FIGHT, RUNES, NEXT, SHIP, SECOND, MORE, WAIT, LAST, THIRD, FINAL, BARRIER, TALK = (TEXT.format(node) for node in (
    "roBgYxCLnSX6YCcJZPSTcS", "mbJzbeuoqd88uTWhMFk4XC", "FSo4xS3s7oaUvgR9S4gFE4", "FMaecBWnTEwA9g6xMWCTgH", "R5EKgHZGDPb7WTHyuSUyBQ",
    "jyPKE3fsNvViJXZcG5Vjp2", "EHy8mqVkjGzJPEcgyFMhSb", "ShbAezJhD2SYN4eLNSBvWS", "cNtvUSmeq6fGkVMsKnv5h9", "qJG4uwG5k4GvdagSMboJyg",
    "A4FpX6zLKZjGZJtWjNfb6d", "NZYxSVwamYKUUGShJHRs2M", "HjUuXLznwkRddVmpJmiYnL", "82Zfm5RcNWcyhAN6sakpuQ", "dmbDetFVucSqXqQZZjwSJC"))


def says(*lines):
    return [(wait, f"side_char_Ikora_quest03_{number:02}") for wait, number in lines]


def tune(number):
    return "music_ikora", f"play_ikora_quest03_section{number:02}"


def story():
    """For missions.plan. How near he has to come and how long he looks at the runes is ours."""
    c = courses.Script(MISSION, TITLE)
    if not c.things:
        return []
    return [
        c.way(PHOENIX, "[R]初见", 6, "出生点 1017", lines=says((0.5, 28), (6.8, 8)), tune=tune(2)),
        c.way(FOLLOW, "[R]凤凰1", 8, "复活-0", lines=says((0.3, 9))),
        c.way(LEAP, "复活-1", 9, lines=says((0.5, 11), (3.5, 12))),  # over the edge: from here he leaps from stone to stone
        c.way(LEAP, "复活-2", 9, "复活-1"),
        c.way(LEAP, "复活-3", 9, "复活-2"),
        c.fight(FIGHT, "战斗2-巫师", "战斗2-补充怪", "战斗2-补充怪1", "战斗2-补充怪2", back=c.back("复活-3"), tune=tune(3)),
        c.way(RUNES, "[I]调查祭坛1", 4),
        c.stay(RUNES, "[I]调查祭坛1", 18, *says((0.3, 13))),
        c.way(NEXT, "复活-4", 8, lines=says((0.3, 15), (4.5, 16))),
        c.way(NEXT, "复活-5", 7, "复活-4", lines=says((0.5, 25))),
        c.way(SHIP, "复活-6", 9, "复活-5"),
        c.way(SHIP, "复活-7", 9, "复活-6", lines=says((0.5, 26))),
        c.fight(SECOND, "战斗4-巫师R", "战斗4-巫师L", "战斗4-补充怪", "战斗4-补充怪1", "战斗4-补充怪2", back=c.back("复活-7")),
        c.way(MORE, "祭坛2-屏障-不可摧毁", 6, lines=says((0.3, 27))),
        c.stay(WAIT, "祭坛2-屏障-不可摧毁", 9, *says((2.6, 18), (3.0, 19))),
        c.way(LAST, "复活-8", 8, tune=tune(4)),
        c.way(LAST, "复活-9", 8, "复活-8"),
        c.way(LAST, "复活-10", 8, "复活-9"),
        c.way(LAST, "复活-11", 9, "复活-10", lines=says((0.5, 20))),
        c.fight(THIRD, "战斗5-补充怪", "战斗5-补充怪1", "战斗5-自爆L", "战斗5-自爆R", back=c.back("复活-11")),
        c.fight(THIRD, "战斗5-后侧", "战斗5-自爆L1", "战斗5-自爆R1"),
        c.fight(THIRD, "战斗5-自爆L2", "战斗5-自爆R2"),
        c.way(FINAL, "[R]目标点指引", 5, lines=says((0.5, 21))),
        c.stay(BARRIER, "[R]目标点指引", 8, *says((1.6, 29), (2.7, 22))),
        c.stay(TALK, "[R]目标点指引", 30, *says((0.3, 23)), tune=tune(5))]

