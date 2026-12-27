"""The rankings (Ghost menu, issue #180) and the titles that belong to their places (docs/rankings.md).

The client asks for a board through the web service `xyq-rank` (server/social.py) and shows the players that it gets. On ours are those of this
server, whether they are online or not: each board is made from what is saved about them when somebody asks. Boards about things that the
server does not keep are empty.

Tables of the client: RankData (the boards), FishRankData (the fish of a board), DCRoleTowerData (the towers of a board), RankTitleData."""
import functools
import math
import re

import combat
import cordon
import gate

SHIFTING = 2010  # the board of the Season Rank (RankConfig.TroveRankID)
TRACKS = {2017: 340302, 2018: 340202, 2019: 340301, 2020: 340201}  # the Sparrow races: board -> track (RankConfig.space2sparrow)
CORDON = 2026, 2126  # fireteams, and everybody for himself
STAGE = 10 ** 8  # points: what a stage of Operation Cordon is worth (UConst.RankStruct.SECRET_REALM_DIFF)
# The Expanse, UConst.RankStruct.DCRANK_*: up to so many floors one is worth so much, less a tenth of a second per point, at most so many of them
FLOORS, FEW, MANY = 90, (100000, 36000), (1000000, 216000)
WORLD = 1  # UConst.RankLevel. The others are regions, which this server does not have
NEW, SEEN = 1, 0  # Plaque_rankTitleData.isNew
NOW = re.compile(r"\d+@cur_board_(\d+)")  # RankStruct.GetCurrentBoardName. The other names are those of earlier seasons and of regions


@functools.lru_cache(None)
def activity(board):
    """The activity of a board. Of the two for the same one, only that of the fireteams says which."""
    rows = combat.table("RankData")
    return rows.get(str(board), {}).get("gameplayID") or next(
        (row.get("gameplayID") for row in rows.values() if row.get("relatedSingleRank") == board), None)


def tower_score(floors, seconds):
    """The client takes both out of the score again (RankingTools.GetDungeonLevelAndTime)."""
    worth, most = MANY if floors > FLOORS else FEW
    return floors * worth + max(0, most - math.ceil(seconds * 10))


def result(avatar, board):
    """What a player has reached on a board: (score, what the client shows about it), or None."""
    if board == SHIFTING:
        state = avatar.get("research", {})
        return (state["score"], {}) if state.get("season") == gate.SEASON and state.get("score") else None
    if board in TRACKS:
        best = avatar.get("tracks", {}).get(str(TRACKS[board]))
        return best and (-best["seconds"], {"costTime": best["seconds"], "vehicleID": best["vehicle"]})
    if board in CORDON:
        state = avatar.get("cordon", {})
        best = state.get("towers", {}).get(str(cordon.tower_of(activity(board) or 0)), {}).get("best")
        if not best or state.get("period") != cordon.period():
            return None
        stage = max(best, key=int)
        return int(stage) * STAGE + min(STAGE - 1, int(best[stage]["score"])), {"roleID": best[stage]["role"]}
    if fish := next((key for key, row in combat.table("FishRankData").items() if row["rankID"] == board), None):
        size = avatar.get("fishing", {}).get("fish", {}).get(fish, {}).get("historyMaxSize")
        return (size, {"size": size}) if size else None
    if row := next((row for row in combat.table("DCRoleTowerData").values() if row.get("rankID") == board), None):
        saved = avatar.get("nine", {}).get("expanse", {})
        done = [saved[str(tower)] for tower in row["gameplayList"] if str(tower) in saved]
        floors, seconds = sum(level for level, _ in done), sum(seconds for _, seconds in done)
        return (tower_score(floors, seconds), {}) if floors else None
    if combat.table("RankData").get(str(board), {}).get("reverse") and (gameplay := activity(board)):
        seconds = avatar.get("records", {}).get(str(gameplay), {}).get("totalTime")
        return (-seconds, {"costTime": seconds, "gameplayID": gameplay}) if seconds else None
    return None


def places(board):
    """Everybody on a board, the best one first: [{"uid", "score", "info", "pos"}]. The better one has more points, so times are negative."""
    found, team = [], combat.table("RankData").get(str(board), {}).get("isMulti")
    for uid, avatar in gate.DB.avatars().items():
        if not avatar.get("name") or not (one := result(avatar, board)):
            continue
        score, facts = one
        # The rows of the page look up rankID and roleID without asking whether they are there; the name is for those who are not online
        info = {"rankID": board, "roleID": avatar.get("role"), "name": avatar["name"], **facts}
        if team:  # whoever he was with, we only know him
            info = {**info, "teamMembers": [uid], "teamData": {uid: {"roleID": info["roleID"], "name": avatar["name"], "roleInfo": {}}}}
        found.append({"uid": uid, "score": score, "info": repr(info)})  # the client reads it with ast.literal_eval
    found.sort(key=lambda one: -one["score"])
    return [{**one, "pos": pos} for pos, one in enumerate(found)]


def web(path, body):
    """The answer to a question about a board."""
    name = NOW.fullmatch(str(body.get("board", "")))
    found = places(int(name[1])) if name else []
    if path == "/get_rank":
        uid, start = str(body.get("uid", "")), int(body.get("start_pos") or 0)
        mine = next((one for one in found if one["uid"] == uid), {"score": 0, "info": "", "pos": -1})
        return {"rank": found[start:start + int(body.get("limit") or 0)], **{key: mine[key] for key in ("score", "info", "pos")}}
    if path == "/get_board_info":
        return {"board_size": len(found)}
    uids = str(body.get("uids", "")).split(",")
    if path == "/query_rank_with_score":
        return {one["uid"]: {key: one[key] for key in ("score", "info", "pos")} for one in found if one["uid"] in uids}
    if path == "/get_entity_detail":
        return {one["uid"]: one["info"] for one in found if one["uid"] in uids}
    return {}


# ---- the titles ----
def titles(uid):
    """Those that a player has for his places now: {title: place}."""
    boards = {}
    for title, row in combat.table("RankTitleData").items():
        if row.get("RankLevel") == WORLD and row.get("rankPos"):
            boards.setdefault(row["rankID"], []).append((int(title), row["rankPos"]))
    found = {}
    for board, rows in boards.items():
        if place := next((one["pos"] + 1 for one in places(board) if one["uid"] == uid), 0):
            found.update({title: place for title, (first, last) in rows if first <= place <= last})
    return found


def state(session):
    return session.playercard.state().setdefault("ranks", {"worn": 0, "seen": []})


def worn(session, had):
    """The one that he shows. Without a place there is none."""
    title = state(session)["worn"]
    return {"titleID": title, "rank": had[title]} if title in had else {"titleID": 0, "rank": 0}


def props(session):
    """Of the component Plaque."""
    had = titles(str(session.avatar["roleid"]))
    return {"curRankTitle": worn(session, had), "rankTitleData": {
        title: {"isNew": SEEN if title in state(session)["seen"] else NEW, "rank": place} for title, place in had.items()}}


def tell(session):
    """What has changed about his titles since the last time."""
    now, before = props(session), getattr(session, "rank_titles", None)
    session.rank_titles = now
    if changed := {"Plaque_" + name: value for name, value in now.items() if not before or before[name] != value}:
        session.set_props(session.avatar_id, changed)


class Handlers:
    """The client's calls, for GateSession."""
    def cs_Plaque__PutOnRankTitle(self, eid, title, *rest):
        if title in titles(str(self.avatar["roleid"])):
            state(self)["worn"] = title
            gate.DB.save()
            tell(self)

    def cs_Plaque__PutOffRankTitle(self, eid, *rest):
        state(self)["worn"] = 0
        gate.DB.save()
        tell(self)

    def cs_Plaque__RankTitleNotIsNew(self, eid, title, *rest):
        if title in titles(str(self.avatar["roleid"])) and title not in state(self)["seen"]:
            state(self)["seen"].append(title)
            gate.DB.save()
            tell(self)
