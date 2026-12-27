"""The client's second service, next to the game server (UniSDK, "SocialMatrix"): name cards, rankings, mail, friends and the chat.
docs/social.md says what goes over the wire."""
import base64
import json
import struct
import sys
import time

import chat
import friends
import gate
import mail
import rankings

HOST, PORT = "social.drloader.local", 5222
HEAD = struct.Struct("<IHB")  # of a frame: its length, which part of the service, and a command
BASE, KEEP_ALIVE, LIST, USERS, HELLO = 1, 1, 3, 4, 5  # the part that is always there, and its commands
# The parts of the service and the number that we give each of them. The client asks for the list and uses it from then on
MODULES = {name: 16 + n for n, name in enumerate(("svc-user", "saf", "igc", "ngsocial", "mesh", "namecard", "socialmatrix_base"))}
SEARCH = {"name", "cursor", "limit"}  # what a search for players holds
NOW = 19  # svc-user: what time it is
BROKEN = 500  # an error of ours; the client has a text for it
BIGGEST = 1 << 20  # bytes of a frame; ours
sessions = {}  # {aid: the session on the game server}. It stays when he leaves
connections = {}  # {aid: his connection to this service}: those are online


def token(aid):
    """What the client logs in with: a JWT that says where the service is. Nobody else ever reads it, so it is not signed."""
    def part(data):
        return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")
    return ".".join([part({"alg": "none", "typ": "JWT"}), part({"aid": str(aid), "tcp": {"addr": f"{HOST}:{PORT}", "rc4": False}, "config": {}}), "local"])


def frame(part, command, data):
    body = json.dumps(data).encode()
    return HEAD.pack(HEAD.size + len(body), part, command) + body


async def serve(reader, writer):
    """One connection. We speak first: a hello without encryption, and three empty texts for what would belong to it."""
    connection = Connection(writer)
    writer.write(struct.pack("<IBBHHH", 12, 0, 0, 0, 0, 0))
    try:
        size, = struct.unpack("<I", await reader.readexactly(4))
        await reader.readexactly(size - 4)
        while True:
            size, part, command = HEAD.unpack(await reader.readexactly(HEAD.size))
            if not HEAD.size <= size <= BIGGEST:
                raise ConnectionError(f"a frame of {size} bytes")
            data = await reader.readexactly(size - HEAD.size)
            connection.receive(part, command, json.loads(data or b"{}"))
            await writer.drain()
    except (EOFError, ConnectionError) as error:  # IncompleteReadError is an EOFError
        gate.LOGF(f"social: closed ({type(error).__name__})")
    finally:
        connection.close()


def push(aid, part, command, payload):
    """Something that he did not ask for, if he is there."""
    if connection := connections.get(aid):
        connection.push(part, command, payload)


def exists(aid):
    return aid in sessions or aid in gate.DB.avatars()


def user(aid):
    aid = str(aid)
    session = sessions.get(aid)
    avatar = session.avatar if session else gate.DB.avatars().get(aid, {})
    return {"aid": aid, "name": avatar.get("name", ""), "is_online": aid in connections}


def search(wish):
    """Players by a part of the name. The client asks for the rest about them itself."""
    wanted, start, many = str(wish["name"]).strip().lower(), friends.number(wish["cursor"]), friends.number(wish["limit"]) or 20
    everybody = {**gate.DB.avatars(), **{aid: session.avatar for aid, session in sessions.items()}}
    found = sorted(aid for aid, avatar in everybody.items() if wanted and wanted in avatar.get("name", "").lower())
    return {"users": [user(aid) for aid in found[start:start + many]], "cursor": start + many if len(found) > start + many else 0}


def keep(aid):
    """His name card as it is now, for when he is not here."""
    if session := sessions.get(aid):
        friends.STORE.get("cards")[aid] = json.loads(json.dumps(session.playercard.fields()))
        friends.STORE.save()


def moved(aid, online):
    """He has come or gone. That he has does not depend on whether his friends can be read."""
    try:
        friends.Friends(sys.modules[__name__], aid).tell(online)
        keep(aid)
    except OSError as error:
        gate.LOGF(f"social: {friends.path()} cannot be read or written: {error!r}")


def card(aid, fields):
    """The name card of a player: the fields that he asks for. Of somebody who is not here, it is the last one."""
    aid = str(aid)
    session = sessions.get(aid)
    data = session.playercard.fields() if session else friends.STORE.get("cards").get(aid)
    if not data:
        return {}
    data = {**data, "onlineState": int(aid in connections)}
    return {name: data[name] for name in fields.split(",") if name in data} if fields else data


def web(service, path, body):
    """The answer of a web service. The client asks for it through this one or, for the profile, by HTTPS."""
    data = {}
    if service == "xyq-namecard" and path == "/GetData":
        data = card(body["id"], body.get("fields"))
    elif service == "xyq-namecard" and path == "/GetMultiData":
        data = {aid: found for aid in str(body["ids"]).split(",") if (found := card(aid, body.get("fields")))}
    elif service == "xyq-rank":
        data = rankings.web(path, body)
        if session := sessions.get(str(body.get("uid"))):
            rankings.tell(session)  # he looks at a board: his place may be another one by now
    gate.LOGF(f"social: web {service}{path} {body} -> {str(data)[:800]}")
    return json.dumps({"msg": "ok", "code": 0, "data": data}).encode()


class Connection:
    def __init__(self, writer):
        self.writer, self.aid, self.pushed, self.over = writer, None, 0, False
        self.later = None  # while a question is answered: what is pushed meanwhile comes after the answer

    def enter(self, aid):
        """The first question says whose connection it is, and that stays so. Whether he is who he says is not checked: before the
        server lets in anybody from another computer, it has to be."""
        aid = str(aid or "")
        self.aid = self.aid or aid or None
        if self.over or aid and aid != self.aid:
            return False
        if self.aid in sessions and connections.get(self.aid) is not self:  # he may be here before he is on the game server
            before, connections[self.aid] = connections.get(self.aid), self
            if before:
                before.over = True
            else:
                moved(self.aid, True)
        return True

    def close(self):
        if self.aid and connections.get(self.aid) is self:  # not when he is back already
            del connections[self.aid]
            moved(self.aid, False)
        self.over = True

    def push(self, part, command, payload):
        if self.later is not None:
            self.later.append((part, command, payload))
            return
        self.pushed += 1
        head = {"rpcid": f"P{self.pushed}", "errorcode": 0, "metaData": {"first-push-packet": "1"} if self.pushed == 1 else {}}
        self.writer.write(frame(part, 0, {"header": head, "body": {
            "cmd": command, "payload": base64.b64encode(json.dumps(payload).encode()).decode()}}))
        gate.LOGF(f"social: to {self.aid}: {part} {command}")

    def receive(self, part, command, message):
        if part == 0:
            self.writer.write(frame(0, 0, {"code": 0}))
            return
        head, body = message.get("header", {}), message.get("body", {})
        if not self.enter(head.get("aid")):
            raise ConnectionError("a question in the name of somebody else, or on a connection that another one has replaced")
        payload = json.loads(base64.b64decode(body["payload"])) if body.get("payload") else None
        error, self.later = 0, []
        try:
            answer = self.answer(part, command, body.get("cmd", 0), payload)
        except friends.Refused as refused:
            answer, error = {}, refused.args[0]
        except OSError as other:
            gate.LOGF(f"social: {part}.{command} {body.get('cmd')}: {other!r}")
            answer, error = {}, BROKEN
        later, self.later = self.later, None
        if part == MODULES["igc"] and body.get("cmd") in chat.COMMANDS:  # what players write to each other is not for the log
            gate.LOGF(f"social: chat {body['cmd']}, {len(str(payload))} characters -> {error or 'done'}, {len(str(answer))} characters")
        elif (part, command) != (BASE, KEEP_ALIVE):
            gate.LOGF(f"social: {part}.{command} {body.get('cmd')} {str(payload)[:1500]} -> {error or ''}{str(answer)[:1500]}")
        self.writer.write(frame(part, command, {"header": {"rpcid": head.get("rpcid"), "errorcode": error, "errormsg": ""}, "body": {
            "cmd": body.get("cmd", 0) + 1, "errorcode": error, "payload": base64.b64encode(json.dumps(answer).encode()).decode()}}))
        for one in later:
            self.push(*one)

    def answer(self, part, command, number, payload):
        if (part, command) == (BASE, LIST):
            return {"modules": [{"name": name, "main_cmd": main} for name, main in MODULES.items()]}
        if (part, command) == (BASE, USERS):
            who = friends.Friends(sys.modules[__name__], self.aid)
            return {"data": [who.user(str(aid)) for aid in payload["aids"]]}
        if part == MODULES["saf"] and self.aid in sessions:
            return friends.Friends(sys.modules[__name__], self.aid).answer(number, payload)
        if part == MODULES["svc-user"] and number == NOW:
            return {"ts": int(time.time())}
        if part == MODULES["svc-user"] and isinstance(payload, dict) and SEARCH <= {*payload}:
            return search(payload)
        if part == MODULES["svc-user"]:
            return {"client_info": user(self.aid)}
        if part == MODULES["igc"] and number in chat.COMMANDS and self.aid in sessions:
            return chat.Chat(sys.modules[__name__], self.aid).answer(number, payload)
        if part == MODULES["igc"] and mail.meant(number, payload) and self.aid in sessions:
            return sessions[self.aid].mail.answer(payload)
        if part == MODULES["mesh"]:
            data = web(payload["service"], payload["uri"], json.loads(base64.b64decode(payload["post_body"] or "") or "{}"))
            return {"service": payload["service"], "headers": {}, "status_code": 200, "response_body": base64.b64encode(data).decode()}
        return {}


class Handlers:
    """The client's calls about it to the game server, for GateSession."""
    def cs_UniSDK__GetLoginToken(self, eid, *rest):
        aid = str(self.avatar["roleid"])
        sessions[aid] = self
        self.entity_call("UniSDK.GetLoginTokenRet", token(aid), False, eid=eid)
