# character.py RECORDING [--again] [--look] [--out FILE]: brings your own character over from a recording of the live game, into
# runtime/gate_db.json, so that you can go on with it in the emulator. When there are several, the client asks at the login
# who it shall be. docs/recordings.md says what a recording is and what the tools need to read it.
#
#   1. The recording has to begin before the login: what a player has comes once, right after it. If there are several logins
#      in it, the last one counts.
#   2. Close the emulator, and run this.
#
# --look only says what is in the recording. --again brings a character over once more: what you have done with it in the
# emulator since is gone then.
#
# The server does this by itself for the recordings in runtime/recordings when it starts (server/newcomers.py). For it there is --out: the
# character goes into that file, and the database stays as it is.
#
# All of it stays on this PC. The recording and the database with a real character are private: never commit or publish them.
import argparse, json, os, sys
sys.path.append(os.path.dirname(os.path.abspath(__file__)))  # not first: tools/dis.py is not Python's dis
import recording  # with it, server/ is in the path
import characters, cordon, draws, gate, handbook, quests, relics, rewards, season, strikes

# What the emulator does not run, or only a part of it, but the client has a screen for: it gets this back as it was. Names of
# components, or of single properties. Nothing about other players is here.
KEPT = set("""AIEmote Achievement Archive AttachmentProcess BlackMarketer Communication Destination DestinyCard Dress DungeonCrawl Emote
    Head Item MasterS4 PersonalInterface Plaque Prestige PrestigeRacing RealmStrike RoleStory SeasonS4 SeasonTreasury
    Seasonpass TeamLevel TowerDefenseOG Trove Tutorial WeaponCatalyst WeaponEnhance WeaponExoticResonance WeaponModule""".split())


def login(path):
    """All the properties of the one who made the recording, at the last login in it."""
    names, found = recording.Names(path), None
    for _, _, _, message, f in recording.messages(path):
        if message == "area_create_entity" and names.of(f[2][0].decode()) == "me" and 6 in f:
            found = {}
            for item in gate.pb_parse(f[6][0]).get(3, []):
                more = recording.content(gate.pb_parse(item))
                found.update(more if isinstance(more, dict) else {})
    return found


# The live server leaves out what a record has from the start
ARTIFACT = {"exp": 0, "level": 1, "enExp": 0, "enLevel": 0, "isNew": 0, "lockFlag": False, "randAttr": {}, "fixAttr": {}, "gotTime": 0, "suitID": 0}
MOD = {"skillNum": 1, "skillValues": [], "refining": 1, "attr": {}, "traitLevel": 0, "traitPerk": "", "getTime": 0, "usingWeapon": []}


def records(me, name, start):
    """Weapons, artifacts or mods, without what the emulator hands out itself: the relic, bare hands. start: what a new one has."""
    return {uid: {**(start or gate.weapon_record(uid, record["weaponID"], record.get("gotTime", 0))), **record}
            for uid, record in me.get("Backpack_" + name, {}).items() if not str(record.get("weaponID", "")).startswith(("relic", gate.BARE_HANDS))}


def wardrobe(me):
    """Ornaments, emotes, duel cards and so on: item -> since when."""
    found = {}
    for name in rewards.WARDROBE.values():
        found.update({item: since for item, since in me.get(name, {}).items() if isinstance(since, int)})
    found.update({item: data.get("time", 0) for item, data in me.get("Dress_dressBag", {}).items()})
    cards = {}
    for item, (cls, _, _) in rewards.items().items():
        if cls in rewards.DUEL:
            name, number = rewards.DUEL[cls]
            cards[name, (rewards.entry("ItemData", item).get("clsParam") or {}).get(number)] = item
    found.update({cards[name, key]: 0 for name, _ in rewards.DUEL.values() for key in me.get(name, {}) if (name, key) in cards})
    return found


def drawn(me):
    """The draws (Draws.props, the other way round)."""
    decks = {pool: {"cards": list(cards), "drawn": list(me.get("Gacha_selectReward", {}).get(pool, [])),
                    "next": list(me.get("Gacha_postReward", {}).get(pool, []))} for pool, cards in me.get("Gacha_poolReward", {}).items()}
    counts = {draws.STANDARD: me.get("Gacha_standardGachaCount"), draws.LIMITED: me.get("Gacha_featuredGachaCount"),
              **me.get("Gacha_eventPoolGachaCounts", {})}
    state = {"decks": decks, "counts": {key: n for key, n in counts.items() if n is not None}, "history": me.get("Gacha_gachaHistory", {}),
             "parts": me.get("Gacha_treasureCardWeightData", {}), "cards": me.get("Gacha_cardRewardData", {}),
             "pools": me.get("Gacha_poolCollectReward", {})}
    for name, key in ("choice", "standardSelfSelectCount"), ("cheaper", "newbie10DrawLeftDiscount"), ("newbie", "newbie30GuaranteeFlag"):
        if "Gacha_" + key in me:
            state[name] = me["Gacha_" + key]
    return state


def fishing(me):
    """What he has fished (Fishing.props, the other way round). Which rewards of his levels he has got is not said here: it comes as
    a call, so they count as got."""
    level, rods = me.get("Fish_level", 1), me.get("Fish_fishRods", {})
    return {"rods": rods, "last": max(rods, default=0), "fish": me.get("Fish_hadFishes", {}), "level": level, "xp": me.get("Fish_exp", 0),
            "claimed": list(range(1, level + 1)), "extra": [me.get("Fish_addLoopLevelCount", 0), me.get("Fish_hadGainLoopLevelCount", 0)],
            "album": me.get("Fish_hadAcquireProgressIndex", 0), "abilities": sorted(me.get("Fish_activeSkills", {})),
            "rod": me.get("Fish_curHoldingRodUID", 0), "bait": me.get("Fish_curFishBaitId", 0)}


def seasonal(me):
    """What he has done in this season, in its Battle Pass, in the Realm of the Nine and so on: what their states save (Season.state and the
    others). When the season or the cycle is another one here, they begin anew by themselves. What is for a week does too."""
    def ones(name):
        return list(me.get(name, []))
    kinds = season.KINDS.items()
    counts, open_ = {}, me.get("SeasonS4_questListenTargets", {})
    for quest, row in season.quests().items():
        if open_.get(quest) and row["targetID"] in season.counted():
            counts[row["targetID"]] = max(open_[quest], counts.get(row["targetID"], 0))
    found = {
        "season": {"id": me.get("Season_seasonID", 0), "stage": me.get("SeasonS4_seasonPhase", 1), "level": me.get("SeasonS4_seasonLevel", 1),
                   "exp": me.get("SeasonS4_seasonExp", 0),
                   "ready": ones("SeasonS4_questFinishs"), "claimed": ones("SeasonS4_questGotRewards"),
                   "points": {number: me.get(f"SeasonS4_{name}Scale", 0) for number, name in kinds},
                   "paid": [step for _, name in kinds for step in ones(f"SeasonS4_{name}ScaleRewards")],
                   "counts": counts, "days": 0, "day": 0, "minutes": 0, "week": 0, "casual": {},
                   "fun": 0, "had": []},
        "pass": {"id": me.get("Seasonpass_seasonID", 0), "exp": me.get("Seasonpass_exp", 0), "gained": me.get("Seasonpass_weekExp", 0), "week": 0,
                 "poster": bool(me.get("Seasonpass_posterShow")), "counts": dict(me.get("Seasonpass_targetData", {})),
                 "ready": {quest: times for quest, times in me.get("Seasonpass_taskData", {}).items() if times}, "rounds": {},
                 "free": ones("Seasonpass_freeReward"), "full": me.get("Seasonpass_fullLvRewardCounts", 0),
                 "adv": me.get("Seasonpass_advState", 0), "paid": ones("Seasonpass_advReward"), "more": me.get("Seasonpass_fullLvAdvRewardCounts", 0),
                 "shown": bool(me.get("Seasonpass_advUnlockShow")), "screen": me.get("Seasonpass_shopUnlockState", 0)},
        "nine": {"records": dict(me.get("DungeonCrawl_record", {})),
                 "expanse": {tower: [one[0], one[2]] for tower, one in me.get("DungeonCrawl_abyssRecord", {}).items() if one[0]}},
        "bounties": {"open": {}, "ready": [], "until": {}, "with": {}, "swaps": {}, "left": 0, "day": 0, "week": 0, "done": 0, "paid": [],
                     "xp": me.get("Bounty_bountyExp", 0), "levels": ones("Bounty_seasonRewardData")},
        "legends": {"week": 0, "cores": {},
                    "tasks": [task for task, state in me.get("Gameplay_LMTaskDict", {}).items() if state == strikes.REWARDED]},
    }
    if me.get("RealmStrike_realmLevelData"):
        towers = {tower: me["RealmStrike_realmLevelData"].get(tower, {}) for tower in (cordon.DIFFUSION, cordon.CONTAINMENT)}
        chosen = me.get("RealmStrike_affixGroupData", {})
        found["cordon"] = {
            "period": me.get("RealmStrike_periodID", 0), "seen": True, "paid": ones("RealmStrike_starRewardData"),
            "towers": {tower: {"open": one.get("unlockLevel", 1), "passed": one.get("maxPassLevel", 0), "first": list(one.get("firstRewardData", [])),
                               "roles": dict(one.get("rolePassLevel", {})), "stars": dict(one.get("roleStarLevel", {}))}
                       for tower, one in towers.items()},
            "modifiers": {tower: {**{name: [0] * number for name, number in cordon.SLOTS.items()}, **chosen.get(tower, {})} for tower in towers}}
    return json.loads(json.dumps(found))  # the keys are texts, as in the database


def avatar(me):
    """The character as the emulator saves it (GateDb)."""
    uid, roles, items = str(me["uid"]), me.get("Role_roleData", {}), dict(me.get("Currency_currencyData", {}))
    for name in rewards.BAGS.values():
        items.update(me.get("Backpack_" + name, {}).get("grids", {}))
    items.update({relics.crystal(role): number for role, number in me.get("Reliquary_specialityItemDict", {}).items()})
    level = me.get("HandBook_chapterLevel", 0)
    waiting = list(me.get("HandBook_targetRewardData", []))
    targets = [t for chapter in handbook.chapters() if chapter <= level for t in handbook.targets(chapter)]
    found = {
        "roleid": uid, "name": me.get("name", ""), "prefabID": me.get("orgCharid") or me.get("charid") or gate.DEFAULT_PREFAB,
        "faceId": me.get("Head_faceID", ""), **{key: me.get(key, 0) for key in ("bodyType", "voice", "pronoun")},
        "login_step": gate.LOGIN_STEP_DONE, "tutorial_complete": True, "first_game": False, "createTime": me.get("createRoleTime", 0),
        "showedSeasonID": me.get("Season_showedSeasonID", me.get("Season_seasonID", 0)),
        "role": me.get("Role_lastFormalRoleId") or me.get("Role_roleID", characters.WOLF),
        "teamLevel": me.get("TeamLevel_level", 1), "teamExp": me.get("TeamLevel_exp", 0), "items": items,
        "weapons": records(me, "weaponData", None),
        "artifacts": records(me, "artifactFragmentData", ARTIFACT), "artifactTags": dict(me.get("Backpack_artifactTag", {})),
        "mods": records(me, "weaponModuleData", MOD), "modLevels": {str(mod): level for mod, level in me.get("WeaponModule_refiningLevel", {}).items()},
        "modTags": dict(me.get("Backpack_weaponModuleTag", {})),
        "latestItems": list(me.get("Backpack_latestItems", [])), "wardrobe": wardrobe(me), "stars": list(me.get("Role_starRoleList", [])),
        "equips": {role: {slot: gun for slot, gun in data.get("equips", {}).items() if slot in ("kinetic", "energy")} for role, data in roles.items()},
        "gone": [gun for role in roles for gun in gate.loadout(uid, int(role[1:]))["Backpack_weaponData"]],  # those he has are in the recording
        "guides": sorted(me.get("Guide_triggeredTutor", {})), "collected": sorted(me.get("Destination_offlineBoxRecord", {})),
        "finished": me.get("Gameplay_finishGameplays", {}), "draws": drawn(me), "fishing": fishing(me),
        "rewardCounts": {"lifeCounts": {control: [n, 0] for control, n in me.get("Reward_lifeCounts", {}).items()}},
        "handbook": {"level": level, "ready": waiting, "score": me.get("HandBook_trainingScore", 0),
                     "claimed": [t for t in targets if t not in waiting and t not in me.get("HandBook_listenTargets", {})]},
        "questsDone": dict.fromkeys(me.get("Task_finishedTaskRecord", {}), 1), "quests": {},
        "pub_info": {"teamLevel": me.get("TeamLevel_level", 1), "region": 0, "name": me.get("name", ""),
                     "lastOnline": me.get("AvatarLogin_thisLoginTime", 0)},
    }
    for quest, data in me.get("Task_taskData", {}).items():  # those that the emulator has the script of
        script = os.path.exists(os.path.join(recording.ROOT, "runtime", "tables", f"taskData_{quest}.json")) and quests.script(quest)
        for node in data.get("nodeMap", {}).values():
            if script and node.get("nodeID") in script["NodeData"]:
                found["quests"][quest] = {"node": node["nodeID"], "done": list(data.get("finishIdxs", []))}
    found.update(seasonal(me))
    # characters.pack: the maps of these have texts and numbers as keys
    found["roles"] = {role: characters.pack({key: value for key, value in data.items() if key != "equips"}) for role, data in roles.items()}
    found["kept"] = {name: characters.pack(value) for name, value in me.items() if KEPT & {name, name.split("_")[0]}}
    return found


def main():
    p = argparse.ArgumentParser(description="Brings your own character over from a recording of the live game.")
    p.add_argument("recording")
    p.add_argument("--look", action="store_true", help="only say what is in it")
    p.add_argument("--again", action="store_true", help="also when the emulator has it already: what you have done with it there is gone then")
    p.add_argument("--out", help="write the character into this file instead (null: there is no login in the recording)")
    a = p.parse_args()
    if not recording.PATHS or not rewards.items():
        sys.exit("The names are missing: make runtime/tables/UPropertyPath.json and the tables first (docs/recordings.md, tools/gamedata.py).")
    me = login(a.recording)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(avatar(me) if me else None, f)
        return
    if not me:
        sys.exit("There is no login in this recording. It has to begin before that, on the title screen.")
    new, there = avatar(me), gate.DB.data["avatars"]
    print(f"team level {new['teamLevel']}, {len(new['roles'])} characters, {len(new['weapons'])} weapons, {len(new['artifacts'])} artifacts, "
          f"{len(new['mods'])} weapon mods, {len(new['wardrobe'])} cosmetics and duel cards, {len(new['items'])} kinds of things in the bags, "
          f"{len(new['questsDone'])} finished quests, {len(me.get('Achievement_finishAchiData', {}))} achievements")
    print(f"{len(new['kept'])} properties that the emulator only keeps, and {len(me)} altogether")
    if a.look:
        return
    if new["roleid"] in there and not a.again:
        sys.exit("The emulator has this character already. --again takes it from the recording once more.")
    gate.DB.add_avatar(new)
    print(f"It is in {gate.DB.path} now." + (" At the next login the client asks who it shall be." if len(there) > 1 else ""))


if __name__ == "__main__":
    main()
