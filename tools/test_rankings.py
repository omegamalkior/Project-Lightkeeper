"""The rankings (server/rankings.py) without the game: python -I tools/test_rankings.py [folder with the tables]"""
import ast
import json
import os
import sys

sys.path.append(os.path.dirname(os.path.abspath(__file__)))  # last: tools/dis.py is not the dis of Python
from simfight import check, done, gate, session

import combat
import cordon
import races
import rankings
import social

sent = []


def same(name, got, want):
    if got != want:
        print(f"  {name}: {got!r}, not {want!r}")
    check(name, got == want, True)


def ask(path, board, name="{}@cur_board_{}", **body):
    """As the client asks, and what its callback gets."""
    answer = json.loads(social.web("xyq-rank", path, {"need_info": 1, "board": name.format(10001, board), **body}))
    same("the answer is good", (answer["msg"], answer["code"]), ("ok", 0))
    return answer["data"]


def order(board):
    """Who is on a board, as the client reads it."""
    rows = ask("/get_rank", board, start_pos=0, limit=50, uid="1")["rank"]
    same("the places", [row["pos"] for row in rows], list(range(len(rows))))
    for row in rows:
        row["info"] = ast.literal_eval(row["info"])
        same("what a row cannot do without", (row["info"]["rankID"], row["info"]["roleID"] is None, bool(row["info"]["name"])), (board, False, True))
        if combat.table("RankData")[str(board)].get("isMulti"):
            same("the fireteam", list(row["info"]["teamData"]), row["info"]["teamMembers"])
    return rows


def client_tower(score):
    """RankingTools.GetDungeonLevelAndTime."""
    worth, most = 100000, 36000
    if score // worth > 90:
        worth, most = 1000000, 216000
    return score // worth, (most - score % worth) / 10


for name in ("RankData", "RankTitleData", "FishRankData", "DCRoleTowerData"):
    if not combat.table(name):
        sys.exit(f"No {name}: tools/gamedata.py makes it from your own copy of the game.")
cordon.period = lambda: 7
same("the tower of the board", cordon.tower_of(1700101), cordon.DIFFUSION)
row = next(row for row in combat.table("DCRoleTowerData").values() if row["rankID"] == 2041)
first, second = map(str, row["gameplayList"][:2])
raid = str(combat.table("RankData")["2007"]["gameplayID"])
fish = next(key for key, one in combat.table("FishRankData").items() if one["rankID"] == 2037)
towers = lambda best: {"period": 7, "towers": {str(cordon.tower_of(1700101)): {"best": best}}}
me = session()
players = gate.DB.data["avatars"] = {
    "1": me.avatar, "2": {"roleid": "2", "name": "Two", "role": "h102"}, "3": {"roleid": "3", "name": "Three", "role": "h308"}, "4": {"roleid": "4", "name": ""}}
me.avatar.update(name="One", role="h104")
for uid, score in ("1", 500), ("2", 900), ("3", 700), ("4", 9999):
    players[uid]["research"] = {"season": gate.SEASON, "score": score, "week": None, "tasks": {}, "rank": 1, "best": 1, "ready": [], "level": 0, "exp": 0, "rewards": [],
                               "emblems": 0, "deck": 0, "cards": [], "decks": []}

# Shifting Gates: the most points first, and nobody without a name
rows = order(2010)
same("Shifting Gates", [(row["uid"], row["score"]) for row in rows], [("2", 900), ("3", 700), ("1", 500)])
mine = ask("/get_rank", 2010, uid="1", limit=1)
same("his own place", (len(mine["rank"]), mine["pos"], mine["score"], ast.literal_eval(mine["info"])["name"]), (1, 2, 500, "One"))
same("a part of it", [row["uid"] for row in ask("/get_rank", 2010, start_pos=1, limit=1, uid="1")["rank"]], ["3"])
same("how many", ask("/get_board_info", 2010), {"board_size": 3})
same("some of them", {uid: one["pos"] for uid, one in ask("/query_rank_with_score", 2010, uids="1,2,99").items()}, {"1": 2, "2": 0})
same("the details of one", list(ask("/get_entity_detail", 2010, uids="3")), ["3"])
players["2"]["research"]["season"] = gate.SEASON - 1
same("the points of an earlier season", [row["uid"] for row in order(2010)], ["3", "1"])

# Nothing to show
for name, board in ("{}@season_board_{}_3", 2010), ("{}@lbs_season_board_{}_1", 2010), ("{}@cur_board_{}", 4016), ("{}@cur_board_{}", 123456), ("odd", 1):
    same(f"an empty board {name} {board}", ask("/get_rank", board, name, start_pos=0, limit=50, uid="1"), {"rank": [], "score": 0, "info": "", "pos": -1})
    same("its size", ask("/get_board_info", board, name), {"board_size": 0})
same("a question that we do not know", ask("/other", 2010), {})

# Times: the shortest first. The client turns the sign around
for uid, seconds in ("1", 610.5), ("2", 540.25):
    players[uid]["records"] = {raid: {"totalTime": seconds}}
for board in 2007, 2107:
    same(f"the times of {board}", [(row["uid"], -row["score"], row["info"]["costTime"]) for row in order(board)], [("2", 540.25, 540.25), ("1", 610.5, 610.5)])

# The Sparrow races have a board for each track, and the race writes the time down
players["2"]["tracks"] = {"340202": {"seconds": 80.0, "vehicle": 6000028}}
race = races.Race(me)
racer = races.Racer(me.avatar_id, "One", "h104", 0, 6000014, "v1011")
race.racers, race.data = {me.avatar_id: racer}, b"D" * 16
race.go_to = race.result = lambda *args: {}
me.rewards.give = lambda *args, **kwargs: None
me.strikes.state = me.season.won = lambda *args, **kwargs: None
for me.dungeon, racer.seconds in (340202, 75.0), (340202, 90.0), (340301, 100.0), (340201, 0.0):
    race.won(2200101, racer)
me.dungeon = None
same("a track", [(row["uid"], row["info"]["costTime"], row["info"]["vehicleID"]) for row in order(2018)], [("1", 75.0, 6000014), ("2", 80.0, 6000028)])
same("another track", [row["uid"] for row in order(2019)], ["1"])
same("a race that he has not finished", order(2020), [])

# Fish, Operation Cordon, The Expanse
players["3"]["fishing"], me.avatar["fishing"] = ({"fish": {fish: {"historyMaxSize": size}}} for size in (4.5, 3.25))
same("the fish", [(row["uid"], row["info"]["size"]) for row in order(2037)], [("3", 4.5), ("1", 3.25)])
me.avatar["cordon"] = towers({"3": {"score": 5000, "role": "h104"}, "10": {"score": 100, "role": "h102"}})
players["2"]["cordon"] = towers({"9": {"score": 90000, "role": "h308"}})
players["3"]["cordon"] = {**towers({"12": {"score": 1, "role": "h308"}}), "period": 6}
for board in rankings.CORDON:
    same(f"Operation Cordon {board}", [(row["uid"], row["score"] // 10 ** 8, row["info"]["roleID"]) for row in order(board)], [("1", 10, "h102"), ("2", 9, "h308")])
me.avatar["cordon"] = {"period": 7, "towers": {str(cordon.tower_of(1700101)): {"passed": 3}}}  # a save from before there were best scores
same("Operation Cordon without scores", [row["uid"] for row in order(2126)], ["2"])
me.avatar["nine"] = {"expanse": {first: [12, 700.0], second: [3, 100.5]}}
players["2"]["nine"] = {"expanse": {first: [12, 600.0], second: [3, 100.0]}}
rows = order(2041)
same("The Expanse", [(row["uid"], *client_tower(row["score"])) for row in rows], [("2", 15, 700.0), ("1", 15, 800.5)])
same("the row of other towers", order(2042), [])
for floors, seconds in (1, 5.0), (90, 3000.0), (91, 9000.0), (144, 100.0):
    same("floors and time", client_tower(rankings.tower_score(floors, seconds)), (floors, seconds))
check("more floors are always better", all(rankings.tower_score(n + 1, 10 ** 6) > rankings.tower_score(n, 0) for n in range(1, 200)), True)

# The titles. He is the second for Shifting Gates
me.set_props = lambda eid, props: sent.append(props)
social.sessions["1"] = me
had = {title: place for title, place in rankings.titles("1").items() if combat.table("RankTitleData")[str(title)]["rankID"] == 2010}
same("one title for a place", list(had.values()), [2])
title = next(iter(had))
same("the title of the second", combat.table("RankTitleData")[str(title)]["rankPos"], [2, 2])
props = me.playercard.props()
same("at the login", (props["Plaque_curRankTitle"]["titleID"], props["Plaque_rankTitleData"][title]), (0, {"isNew": 1, "rank": 2}))
me.cs_Plaque__RankTitleNotIsNew(b"", title)
same("seen", sent[-1]["Plaque_rankTitleData"][title], {"isNew": 0, "rank": 2})
me.cs_Plaque__PutOnRankTitle(b"", title)
same("he wears it", sent[-1], {"Plaque_curRankTitle": {"titleID": title, "rank": 2}})
same("on his name card", me.playercard.fields()["rankTitle"], {"titleID": title, "rank": 2})
me.cs_Plaque__PutOnRankTitle(b"", 999)
same("one that he does not have", rankings.state(me)["worn"], title)
players["3"]["research"]["score"] = 1  # now he is the first
sent.clear()
ask("/get_rank", 2010, uid="1", limit=1)
same("another place, another title", (sent[-1]["Plaque_curRankTitle"], title in sent[-1]["Plaque_rankTitleData"]), ({"titleID": 0, "rank": 0}, False))
sent.clear()
ask("/get_rank", 2010, uid="1", limit=1)
same("nothing new", sent, [])
first = next(title for title in rankings.titles("1") if combat.table("RankTitleData")[str(title)]["rankID"] == 2010)
me.cs_Plaque__PutOnRankTitle(b"", first)
me.cs_Plaque__PutOffRankTitle(b"")
same("he takes it off", sent[-1], {"Plaque_curRankTitle": {"titleID": 0, "rank": 0}})

# Without the tables, as with files from before this
table, combat.table = combat.table, lambda name: {} if name.startswith(("Rank", "Fish", "DCRole")) else table(name)
rankings.activity.cache_clear()
same("no tables, no titles", rankings.titles("1"), {})
same("and still an answer", ask("/get_rank", 2007, start_pos=0, limit=50, uid="1")["rank"], [])
done()
