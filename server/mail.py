"""The mailbox (docs/social.md). Its letters come from a file that the player writes himself, mail.json next to the saved characters:

    [{"id": "hello", "title": "Hello", "text": "Welcome back", "items": {"2500023": 100}}]

Everybody gets every letter once. What each one has done with it is saved in avatar["mail"]: {id: {"sent": when, "states": [...]}}, in
milliseconds, and no two at the same time: the client asks for the next ones by the time of the last.
The client asks for its mail through the second service (social.py, part igc), and for what is in a letter from the game server."""
import json
import os
import time

import gate
import rewards

STATES = READ, TAKEN = "read", "rewarded"  # as NewMailManager calls them. The client sends others itself, when it deletes a letter
FOREVER = 10 * 365 * 86400  # seconds that a letter is kept; ours
LIST, MARK = 323, 329  # the client's questions: for its letters, and what it has done with some
# What else a letter of the live game has in `extra`, for the kinds of things that ours do not hold
EXTRA = {"equipLvInfo": {}, "equipList": [], "artifactFragmentList": [], "moduleList": [], "icon": "icon_mail_avatar_01", "survey": "",
         "isOperGM": False, "mailTemplateID": 0, "escapeDict": {}, "titleDict": {}}
ASKS = {"before_time", "beg_ts", "end_ts", "limit", "fields", "tags", "types", "includeStates", "excludeStates", "reverse", "content_key"}
SECONDS = 1e11  # a time below this is in seconds, one above in milliseconds


def path():
    return os.path.join(os.path.dirname(os.path.abspath(gate.DB.path)), "mail.json")


def letters():
    """{id: letter}. The file is read again each time, so a new letter is there the next time the client looks."""
    try:
        with open(path(), encoding="utf-8") as f:
            found = json.load(f)
        return {str(one["id"]): one for one in found}
    except FileNotFoundError:
        return {}
    except (ValueError, KeyError, TypeError, OSError) as error:
        gate.LOGF(f"mail: {path()} is left out: {error!r}")
        return {}


def things(letter):
    """The items in a letter that the game knows: {item: how many}."""
    items = letter.get("items")
    return {int(item): int(number) for item, number in (items.items() if isinstance(items, dict) else ())
            if str(item).isdigit() and rewards.entry("ItemData", item) and isinstance(number, int) and number > 0}


class Mail:
    """That of a session's player."""
    def __init__(self, session):
        self.session = session

    def state(self):
        state = self.session.avatar.setdefault("mail", {})
        for letter in letters():
            if letter not in state:
                last = max((one["sent"] for one in state.values()), default=0)
                state[letter] = {"sent": max(int(time.time() * 1000), last + 1), "states": []}
        return state

    def row(self, name):
        """A letter as the client wants it (MailInfo). Times are in milliseconds. What is in it is in `extra`, as in the live game."""
        letter, one = letters()[name], self.state()[name]
        extra = {"itemDict": {str(item): number for item, number in things(letter).items()}, **EXTRA}
        sender = str(letter.get("from", ""))
        return {"mailId": name, "uniqueId": name, "from": sender, "from_str": sender, "type": 0, "title": str(letter.get("title", "")),
                "content": str(letter.get("text", "")), "extra": json.dumps(extra), "states": list(one["states"]), "send_at": one["sent"],
                "view_send_at": one["sent"], "create_at": one["sent"], "valid_time": FOREVER * 1000,
                "expire_at": one["sent"] + FOREVER * 1000}

    def listed(self, wish):
        """The letters that a question is about, the newest first."""
        known, state = letters(), self.state()
        with_, without = {*(wish.get("includeStates") or ())}, {*(wish.get("excludeStates") or ())}
        begin, end, before = (wish.get(name) or 0 for name in ("beg_ts", "end_ts", "before_time"))
        begin, end, before = (moment * 1000 if moment < SECONDS else moment for moment in (begin, end, before))
        found = [name for name, one in state.items() if name in known and not deleted(one) and not without & {*one["states"]}
                 and (not with_ or with_ & {*one["states"]}) and begin <= one["sent"] and (not end or one["sent"] <= end)
                 and (not before or one["sent"] < before)]
        return sorted(found, key=lambda name: -state[name]["sent"])

    def answer(self, wish):
        """The client's questions differ in what they hold: we go by that, not by their numbers, of which we only know two."""
        if "mails" in wish:  # what he has done with some letters
            done = [one for one in wish["mails"] if self.mark(str(one.get("mailId")), one.get("states") or (), one.get("del_states") or ())]
            # The live server sends the whole letter back, with all its states and not only the new ones
            return {"mails": [{"mail": {**self.row(str(one["mailId"])), "del_states": one.get("del_states") or []}} for one in done]}
        if "mailIds" in wish:
            found = [name for name in map(str, wish["mailIds"]) if name in self.listed({})]
            return {"mails": {name: self.row(name) for name in found}}
        found = self.listed(wish)
        if not {"limit", "before_time", "beg_ts"} & {*wish}:
            return {"total": len(found), "has_more": False}
        some = found[:wish.get("limit") or None]
        return {"count": len(some), "has_more": len(some) < len(found), "nextCursor": -1, "data": [self.row(name) for name in some]}

    def mark(self, name, more, less=()):
        """TAKEN is ours to say: otherwise a letter could be emptied without its things."""
        if name not in letters():
            return False
        one = self.state()[name]
        states = dict.fromkeys([*one["states"], *(state for state in more if state != TAKEN)])
        one["states"] = [state for state in states if state == TAKEN or state not in less]
        gate.DB.save()
        return True

    def take(self, *names):
        """What is in these letters; they count as emptied once he has it. The client marks them as read itself (NewMailManager._OnReceiveMail)."""
        state, known, taken, found = self.state(), letters(), [], {}
        for name in dict.fromkeys(names):
            if name in known and TAKEN not in state[name]["states"] and not deleted(state[name]) and things(known[name]):
                taken.append(name)
                for item, number in things(known[name]).items():
                    found[item, None] = found.get((item, None), 0) + number
        if taken:
            with gate.DB.whole():
                self.session.rewards.give(Mail=found)
                for name in taken:
                    state[name]["states"].append(TAKEN)
                gate.DB.save()
            self.session.log(f"mail: {taken} taken")
            self.session.entity_call("Mail.GetMailRewardResult", taken, eid=self.session.avatar_id)


def meant(number, wish):
    """Whether a question to igc is about mail: the chat asks there too. A question about letters that does not name any names states."""
    return isinstance(wish, dict) and (number in (LIST, MARK) or "mails" in wish or "mailIds" in wish or {*wish} <= ASKS and bool(
        {"includeStates", "excludeStates"} & {*wish}))


def deleted(one):
    """The name of that state is a constant of the client that we have not seen; the calls for it are "Deleted" and "delete"."""
    return any(state.lower().startswith("del") for state in one["states"] if isinstance(state, str))


class Handlers:
    """The client's calls about it to the game server, for GateSession."""
    def cs_Mail__GetSingleMailReward(self, eid, name, *rest):
        self.mail.take(str(name))

    def cs_Mail__GetAllMailReward(self, eid, *rest):
        self.mail.take(*self.mail.listed({}))
