"""The player's profile (tap on his name in the Ghost menu) and his name card: emblem, title, signature, and how far he has got. docs/social.md.

What he has and what he shows are properties of his avatar (Plaque and PersonalInterface in the client). The numbers on the page come from the
social service (social.py) as a "name card", also those of other players. Tables: EmblemData, ImpressionData.
Saved in avatar["card"]."""
import time

import combat
import gate
import rankings
import rewards
import shops

EMBLEM, IMPRESSION, SKIN = 47010, 48001, 100101  # what a new character wears (from a recording)
# The class of the item -> the sets of bits in which the client looks for it and for its red dot
SETS = {"plaque": ("plaqueDict", "isPlaqueNew"), "impression": ("impressionDict", "isImpressionNew"),
        "themeSkin": ("themeSkinDict", "newThemeSkin")}
TITLE = "title"
CLASSES = *SETS, TITLE
TIMES = {"plaque": "plaqueGetTime", "impression": "impressionGetTime"}
NEW, SEEN = 0, 1  # Plaque_titleData
SHOWN = {"mainRoleID": "h308", "mainWeaponUid": "", "roleDisplayList": [], "weaponDisplayList": [], "badgeDisplayList": [], "signature": "",
         "privacySetting": {"usingRolePrivacy": 0, "activityPrivacy": 0}, "roleEmoteDict": {}}  # PersonalInterface, and as it begins: Wolf
LONGEST, CHANGES = 60, 5  # characters of a signature, and how often he can change it in a month (as the client shows)
RENAME, VALID = 5930001, "valid"  # the Rename Card (ConstData.CHANGE_NAME_ITEM_ID_NEW); UConst.NameValidityResult
EXOTIC = 6  # ItemData.quality
# Its page Stats: for each kind of activity (ActivityRuleData.gameplayType) the field, and what in it says how often and how well
STATS = {20: ("trove", "playTimes", "best"), 6: ("gh", "passTimes", "goldTimes"), 4: ("abyssNew", "passTimes", "towerBestFloors"),
         42: ("realmStrike", "passTimes", "periodData"), 11: ("pvp", "playTimes", "kills"), 2005: ("grandmaster", "passTimes", "best")}


def number(item):
    """The emblem, impression, title or theme that an item is, or None. Of a few the client only has the item, without a picture."""
    if found := rewards.entry("ItemData", item).get("clsParam", {}).get("id"):
        table = {"plaque": "EmblemData", "impression": "ImpressionData"}.get(rewards.items()[item][0])
        return found if not table or str(found) in combat.table(table) else None
    return next((row["id"] for row in combat.table("ImpressionData").values() if row.get("itemID") == item), None)


def impression(emblem):
    """The one that belongs to an emblem, or None."""
    motif = combat.table("EmblemData").get(str(emblem), {}).get("impressionID")
    return motif if str(motif) in combat.table("ImpressionData") else None


class PlayerCard:
    """That of a session's player."""
    def __init__(self, session):
        self.session, self.told = session, False

    def state(self):
        now = int(time.time())
        return self.session.avatar.setdefault("card", {
            "plaque": {str(EMBLEM): now}, "impression": {str(IMPRESSION): now, str(EMBLEM + 1000): now}, "themeSkin": {str(SKIN): now},
            "title": {}, "new": [], "emblem": EMBLEM, "motif": IMPRESSION, "theme": SKIN, "worn": 0, "shown": {}})

    def props(self):
        """For the login. The sets of bits follow later (arrive)."""
        state = self.state()
        self.expire()
        for emblem in state["plaque"]:  # each has an impression. A server without the table of the emblems could not give it
            if motif := impression(emblem):
                state["impression"].setdefault(str(motif), state["plaque"][emblem])
        titles = state["title"]
        found = {"curPlaqueID": state["emblem"], "curImpressionID": state["motif"], "curThemeSkinID": state["theme"], "curTitle": state["worn"],
                 "titleData": {int(title): one["seen"] for title, one in titles.items()},
                 "titleGetTime": {int(title): one["since"] for title, one in titles.items()},
                 "titleExpiredTime": {int(title): one["until"] for title, one in titles.items() if one.get("until")},
                 "titleReceiveCnt": {int(title): one["times"] for title, one in titles.items()},
                 "plaqueExpiredTime": {}, "isOpendPlaque": state.get("opened", False), **rankings.props(self.session), **{
                     name: {int(thing): since for thing, since in state[kind].items()} for kind, name in TIMES.items()}}
        return {"PersonalInterface_setSignatureCnt": self.changes(), "Name_freeChangeNameCnt": state.get("renamed", 0),
                **{"Plaque_" + name: value for name, value in found.items()},
                **{"PersonalInterface_" + name: state["shown"].get(name, value) for name, value in SHOWN.items()}}

    def expire(self):
        """Some titles are only for a time."""
        state, now = self.state(), time.time()
        for title in [title for title, one in state["title"].items() if one.get("until", now) < now]:
            del state["title"][title]
            if state["worn"] == int(title):
                state["worn"] = 0

    def arrive(self):
        """After the login the client has empty sets of bits."""
        if not self.told:
            self.told = True
            state = self.state()
            for kind, (owned, new) in SETS.items():
                for thing in map(int, state[kind]):
                    self.bit(owned, thing, True)
                    if [kind, thing] in state["new"]:
                        self.bit(new, thing, True)

    def bit(self, name, index, on):
        self.session.entity_call("Plaque.BitsetAutoSyncFunc", name, index, on, eid=self.session.avatar_id)

    def tell(self, *path, value):
        self.session.set_attr(self.session.avatar_id, ["Plaque_" + path[0], *path[1:]], value)

    def receive(self, item):
        """He gets an emblem, with the impression that belongs to it, a title or a theme."""
        kind, thing, state, now = rewards.items()[item][0], number(item), self.state(), int(time.time())
        if thing is None:
            return
        if kind == TITLE:
            one = state[TITLE].setdefault(str(thing), {"seen": NEW, "since": now, "times": 0})
            one["times"] += 1
            if last := rewards.entry("ItemData", item)["clsParam"].get("time"):
                one["until"] = now + last
                self.tell("titleExpiredTime", thing, value=one["until"])
            self.tell("titleGetTime", thing, value=one["since"])
            self.tell("titleReceiveCnt", thing, value=one["times"])
            self.tell("titleData", thing, value=one["seen"])
            return
        self.own(kind, thing)
        if kind == "plaque" and (motif := impression(thing)):
            self.own("impression", motif)

    def own(self, kind, thing):
        state, (owned, new) = self.state(), SETS[kind]
        if str(thing) in state[kind]:
            return
        state[kind][str(thing)] = int(time.time())
        state["new"].append([kind, thing])
        if kind in TIMES:
            self.tell(TIMES[kind], thing, value=state[kind][str(thing)])
        self.bit(owned, thing, True)
        self.bit(new, thing, True)

    def seen(self, kind, thing):
        """He has looked at it: no red dot any more."""
        if [kind, thing] in self.state()["new"]:
            self.state()["new"].remove([kind, thing])
            gate.DB.save()
            self.bit(SETS[kind][1], thing, False)

    def wear(self, kind, thing):
        """An emblem, an impression or a theme."""
        name, saved = {"plaque": ("curPlaqueID", "emblem"), "impression": ("curImpressionID", "motif"),
                       "themeSkin": ("curThemeSkinID", "theme")}[kind]
        if str(thing) in self.state()[kind]:
            self.state()[saved] = thing
            gate.DB.save()
            self.tell(name, value=thing)
            self.seen(kind, thing)

    def title(self, thing):
        """Which one he wears; 0: none."""
        if not thing or str(thing) in self.state()[TITLE]:
            self.state()["worn"] = thing
            gate.DB.save()
            self.tell("curTitle", value=thing)

    def show(self, name, value):
        """Something else that he shows on the page."""
        self.state()["shown"][name] = value
        gate.DB.save()
        self.session.set_props(self.session.avatar_id, {"PersonalInterface_" + name: value})

    def changes(self):
        """How often he can still change his signature this month."""
        times, when = self.state().get("signed", (0, 0))
        return CHANGES - times * (when == shops.period(shops.MONTH))

    def sign(self, text):
        if left := self.changes():
            self.state()["signed"] = CHANGES - left + 1, shops.period(shops.MONTH)
            self.show("signature", text[:LONGEST])
            self.session.set_props(self.session.avatar_id, {"PersonalInterface_setSignatureCnt": left - 1})

    def rename(self, name):
        """The client has looked whether the name is allowed. The first change is free, any other costs a Rename Card."""
        state, avatar, me = self.state(), self.session.avatar, self.session.avatar_id
        if not name or state.get("renamed") and not self.session.rewards.pay(RENAME, 1):
            return
        state["renamed"] = state.get("renamed", 0) + 1
        avatar["name"] = name
        avatar.get("pub_info", {})["name"] = name
        gate.DB.save()
        self.session.set_props(me, {"name": name, "Name_freeChangeNameCnt": state["renamed"]})
        self.session.entity_call("Name.ChangeNameResult", VALID, eid=me)
        self.session.rewards.tell()

    # ---- what the social service says about him ----
    def fields(self):
        """The name card: everything that we know. The client asks for some of it."""
        session, avatar, state = self.session, self.session.avatar, self.state()
        weapons = {item for item in avatar.get("acquired", []) if "bitSetIndex" in rewards.entry("ItemData", item)}
        return {"id": session.avatar_id.decode(), "uid": int(avatar["roleid"]), "name": avatar.get("name", ""), "level": 1,
                "teamLevel": avatar.get("teamLevel", 1), "seasonLevel": session.season.state()["level"], "onlineState": 1,
                "usingRoleID": session.characters.role, "createRoleTime": int(avatar.get("createTime", 0)),
                "roleNum": len(session.characters.equips), "weaponNum": len(weapons),
                "exoticWeaponNum": sum(rewards.entry("ItemData", item).get("quality") == EXOTIC for item in weapons),
                "plaqueID": state["emblem"], "impressionID": state["motif"], "themeSkinID": state["theme"], "title": state["worn"],
                "rankTitle": rankings.props(session)["curRankTitle"],
                "titleReceiveCnt": {title: one["times"] for title, one in state["title"].items()},
                "faceId": avatar.get("faceId", 0), "faceCreateData": avatar.get("faceCreateData", {}),
                "signature": state["shown"].get("signature", ""), **SHOWN["privacySetting"], **state["shown"].get("privacySetting", {}),
                "guildName": "", "guildId": "", "tempGuild": 0, "AchiNum": session.triumphs.points(),
                "badgeNum": len(session.triumphs.state()["seals"]), **self.stats()}

    def stats(self):
        """How often he has done what, and how well. We only know it from all times; since our server only knows one season, it is the same."""
        session, found = self.session, {}
        times, cordon = dict.fromkeys(STATS, 0), session.cordon.state()
        for gameplay, many in session.avatar.get("finished", {}).items():
            kind = combat.table("ActivityRuleData").get(gameplay, {}).get("gameplayType")
            if kind in times:
                times[kind] += many
        best = {20: session.research.state()["best"], 4: {str(tower): level for tower, (level, *_) in session.nine.climbed().items() if level},
                42: {str(cordon["period"]): {f"level{name}1": it["passed"] for name, it in zip("AB", cordon["towers"].values())}}}
        for kind, (field, often, well) in STATS.items():
            one = {often: times[kind], well: best.get(kind, 0)}
            found[field + "SimpleTotal"] = found[f"{field}BattleSeason_{gate.SEASON}"] = one
        return found


class Handlers:
    """The client's calls, for GateSession."""
    def cs_Plaque__PutOnPlaque(self, eid, emblem, *rest):
        self.playercard.wear("plaque", emblem)

    def cs_Plaque__RecordFirstOpenPlaque(self, eid, *rest):
        self.playercard.state()["opened"] = True
        self.playercard.tell("isOpendPlaque", value=True)

    def cs_Plaque__PutOnImpression(self, eid, impression, *rest):
        self.playercard.wear("impression", impression)

    def cs_Plaque__CheckNewPlaque(self, eid, emblem, *rest):
        self.playercard.seen("plaque", emblem)

    def cs_Plaque__CheckNewImpression(self, eid, impression, *rest):
        self.playercard.seen("impression", impression)

    def cs_Plaque__EquipTitle(self, eid, title, *rest):
        self.playercard.title(title)

    def cs_Plaque__PutOffTitle(self, eid, *rest):
        self.playercard.title(0)

    def cs_Plaque__NotIsNew(self, eid, title, *rest):
        if one := self.playercard.state()[TITLE].get(str(title)):
            one["seen"] = SEEN
            gate.DB.save()
            self.playercard.tell("titleData", title, value=SEEN)

    def cs_Plaque__PutOnThemeSkin(self, eid, skin, *rest):
        self.playercard.wear("themeSkin", skin)

    def cs_Plaque__CheckNewThemeSkin(self, eid, skin, *rest):
        self.playercard.seen("themeSkin", skin)

    def cs_Name__Rename(self, eid, name, *rest):
        self.playercard.rename(str(name).strip())

    def cs_PersonalInterface__SetSignature(self, eid, text, *rest):
        self.playercard.sign(str(text))

    def cs_PersonalInterface__SetPrivacy(self, eid, key, value, *rest):
        shown = self.playercard.state()["shown"].get("privacySetting", SHOWN["privacySetting"])
        if key in shown:
            self.playercard.show("privacySetting", {**shown, key: value})

    def cs_PersonalInterface__SetMainDisplay(self, eid, role, weapon, *rest):
        if role in self.characters.equips and (not weapon or weapon in self.weapons):
            self.playercard.show("mainRoleID", role)
            self.playercard.show("mainWeaponUid", weapon or "")

    def cs_PersonalInterface__SetRoleDisplay(self, eid, roles, *rest):
        self.playercard.show("roleDisplayList", roles)

    def cs_PersonalInterface__SetWeaponDisplay(self, eid, weapons, *rest):
        self.playercard.show("weaponDisplayList", weapons)

    def cs_PersonalInterface__SetBadgeDisplay(self, eid, badges, *rest):
        self.playercard.show("badgeDisplayList", badges)
