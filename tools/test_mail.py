"""The mail (server/mail.py) without the game: python -I tools/test_mail.py [folder with the tables]"""
import base64
import json
import os
import sys

sys.path.append(os.path.dirname(os.path.abspath(__file__)))  # last: tools/dis.py is not the dis of Python
from simfight import check, done, gate, session

import mail
import social

ITEM = 2500023
IGC = social.MODULES["igc"]


def same(name, got, want):
    if got != want:
        print(f"  {name}: {got!r}, not {want!r}")
    check(name, got == want, True)


def write(text):
    with open(mail.path(), "w", encoding="utf-8") as f:
        f.write(text if isinstance(text, str) else json.dumps(text))


class Writer:
    def write(self, data):
        self.data = data


def ask(cmd, wish, part=IGC, aid="1"):
    """A question as it comes from the client, and our answer."""
    wire = Writer()
    social.Connection(wire).receive(part, 1, {"header": {"rpcid": 7, "aid": aid}, "body": {
        "cmd": cmd, "payload": base64.b64encode(json.dumps(wish).encode()).decode()}})
    answer = json.loads(wire.data[social.HEAD.size:])
    same("the answer belongs to the question", (answer["header"]["rpcid"], answer["body"]["cmd"]), (7, cmd + 1))
    return json.loads(base64.b64decode(answer["body"]["payload"]))


def written(who, act):
    """Everything that is written to the file during act(): what a server that stops then would find."""
    found, patched = [], gate.DB.save
    del gate.DB.save  # the real one (simfight has put it away)
    gate.DB.write = lambda: found.append(json.loads(json.dumps(who.avatar)))
    try:
        act()
    finally:
        gate.DB.save = patched
        del gate.DB.write
    return found


def paying(who):
    """A reward that saves in the middle, as team XP and others do."""
    def give(*rewards, **more):
        who.avatar["bag"] = who.avatar.get("bag", 0) + 1
        gate.DB.save()
    return give


ALL = {"before_time": 0, "limit": 50, "excludeStates": ["deleted"]}
me = session()
social.sessions["1"] = me
sent, given = [], []
me.entity_call = lambda name, *args, **kw: sent.append((name, *args))
me.rewards.give = lambda *rewards, **more: given.append((rewards, more))

same("no file, no mail", ask(323, ALL), {"count": 0, "has_more": False, "nextCursor": -1, "data": []})
for broken in ("{", '{"a": 1}', "[1]", "[{}]", "null"):
    write(broken)
    same("a broken file is left out", ask(323, ALL)["data"], [])
write([{"id": "a", "title": "A", "text": "one", "items": {str(ITEM): 5, "999999999": 1, "x": 1, "200": -3}}, {"id": "b", "title": "B"},
       {"id": 3, "items": [1]}])
found = ask(323, ALL)
same("all letters", sorted(one["mailId"] for one in found["data"]), ["3", "a", "b"])
letter = next(one for one in found["data"] if one["mailId"] == "a")
same("what is in it", (letter["title"], letter["content"], letter["type"], letter["states"]), ("A", "one", 0, []))
same("the things in it, those that there are", json.loads(letter["extra"])["itemDict"], {str(ITEM): 5})
same("none in the others", {one["mailId"]: json.loads(one["extra"])["itemDict"] for one in found["data"] if one["mailId"] != "a"}, {"b": {}, "3": {}})
same("not over, by the rule of the client", (letter["send_at"] + letter["valid_time"]) / 1000 > me.avatar["mail"]["a"]["sent"] / 1000, True)
same("a number of them", (len(ask(323, {**ALL, "limit": 2})["data"]), ask(323, {**ALL, "limit": 2})["has_more"]), (2, True))
same("how many", ask(999, {"excludeStates": ["deleted"]}), {"total": 3, "has_more": False})
same("certain ones", [*ask(999, {"mailIds": ["b", "zzz"]})["mails"]], ["b"])
now = letter["send_at"]
same("before they came", ask(323, {**ALL, "before_time": now - 1000})["data"], [])
same("the same in seconds", len(ask(323, {**ALL, "before_time": now // 1000 + 1})["data"]), 3)

first = ask(323, {**ALL, "limit": 2})
rest = ask(323, {**ALL, "limit": 2, "before_time": first["data"][-1]["send_at"]})
same("page by page, though they came together", ([one["mailId"] for one in first["data"] + rest["data"]], rest["has_more"]), (["3", "b", "a"], False))

# ---- reading, taking, deleting ----
same("read", ask(999, {"mails": [{"mailId": "a", "uniqueId": "a", "states": ["read"], "del_states": []}]})["mails"][0]["mail"]["mailId"], "a")
same("unknown letters are not marked", ask(999, {"mails": [{"mailId": "zzz", "states": ["read"]}]}), {"mails": []})
same("kept", me.avatar["mail"]["a"]["states"], ["read"])
ask(999, {"mails": [{"mailId": "a", "states": ["rewarded"]}]})
same("the client cannot say that it is taken", me.avatar["mail"]["a"]["states"], ["read"])
me.cs_Mail__GetSingleMailReward(b"", "b")
me.cs_Mail__GetSingleMailReward(b"", "zzz")
same("nothing in it", (given, sent), ([], []))
good, me.rewards.give = me.rewards.give, lambda *rewards, **more: 1 / 0
try:
    me.cs_Mail__GetSingleMailReward(b"", "a")
except ZeroDivisionError:
    pass
same("not emptied when giving it fails", (me.avatar["mail"]["a"]["states"], sent), (["read"], []))
me.rewards.give = good
me.cs_Mail__GetSingleMailReward(b"", "a")
same("taken", (given, sent), ([((), {"Mail": {(ITEM, None): 5}})], [("Mail.GetMailRewardResult", ["a"])]))
ask(999, {"mails": [{"mailId": "a", "states": [], "del_states": ["rewarded", "read"]}]})
me.cs_Mail__GetSingleMailReward(b"", "a")
me.cs_Mail__GetAllMailReward(b"")
same("only once", len(given), 1)
back = ask(mail.MARK, {"mails": [{"mailId": "a", "uniqueId": "", "states": ["read"], "del_states": []}]})["mails"][0]["mail"]
same("the whole letter comes back, with all its states", (back["title"], sorted(back["states"]), json.loads(back["extra"])["itemDict"]),
     ("A", ["read", "rewarded"], {str(ITEM): 5}))
ask(999, {"mails": [{"mailId": "a", "states": ["read"]}]})
same("those that can be deleted", [one["mailId"] for one in ask(999, {"beg_ts": 0, "end_ts": 0, "limit": 0, "includeStates": ["read"],
                                                                    "excludeStates": ["keep"]})["data"]], ["a"])
ask(999, {"mails": [{"mailId": "a", "states": ["deleted"]}]})
same("deleted", sorted(one["mailId"] for one in ask(323, ALL)["data"]), ["3", "b"])
write([{"id": "a", "items": {str(ITEM): 5}}, {"id": "c", "items": {str(ITEM): 1}}])
same("a new letter, and a deleted one stays away", [one["mailId"] for one in ask(323, ALL)["data"]], ["c"])
me.cs_Mail__GetAllMailReward(b"")
same("all at once", given[-1], ((), {"Mail": {(ITEM, None): 1}}))

# ---- the server may stop at any moment ----
write([{"id": "d", "items": {str(ITEM): 5}}])
ask(323, ALL)
me.avatar.pop("bag", None)
me.rewards.give = paying(me)
saves = written(me, lambda: me.cs_Mail__GetSingleMailReward(b"", "d"))
same("the reward and that he has had it", [(one["bag"], one["mail"]["d"]["states"]) for one in saves], [(1, [mail.TAKEN])])
me.cs_Mail__GetSingleMailReward(b"", "d")
same("not twice", me.avatar["bag"], 1)

# ---- others ----
same("the chat is not mail", [ask(999, wish) for wish in ({}, {"channel": 1, "limit": 5}, {"limit": 5, "beg_ts": 1})], [{}] * 3)
same("nor are friends", ask(323, ALL, part=social.MODULES["saf"]), {})
same("somebody who is not here", ask(323, ALL, aid="2"), {})
done()
