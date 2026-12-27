"""The client's second service, next to the game server (UniSDK, "SocialMatrix"): name cards, rankings, mail, friends and the chat.
docs/social.md says what goes over the wire."""
import base64
import json
import struct

import gate
import mail
import rankings

HOST, PORT = "social.drloader.local", 5222
HEAD = struct.Struct("<IHB")  # of a frame: its length, which part of the service, and a command
BASE, KEEP_ALIVE, LIST, USERS, HELLO = 1, 1, 3, 4, 5  # the part that is always there, and its commands
# The parts of the service and the number that we give each of them. The client asks for the list and uses it from then on
MODULES = {name: 16 + n for n, name in enumerate(("svc-user", "saf", "igc", "ngsocial", "mesh", "namecard", "socialmatrix_base"))}
sessions = {}  # {aid: the session on the game server}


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
    size, = struct.unpack("<I", await reader.readexactly(4))
    await reader.readexactly(size - 4)
    while True:
        try:
            size, part, command = HEAD.unpack(await reader.readexactly(HEAD.size))
            data = await reader.readexactly(size - HEAD.size)
        except (EOFError, ConnectionError):  # IncompleteReadError is an EOFError
            gate.LOGF("social: closed")
            return
        connection.receive(part, command, json.loads(data or b"{}"))
        await writer.drain()


def user(aid):
    session = sessions.get(aid)
    return {"aid": aid, "name": session.avatar.get("name", "") if session else "", "is_online": bool(session)}


def card(aid, fields):
    """The name card of a player who is on our server: the fields that he asks for."""
    if not (session := sessions.get(str(aid))):
        return {}
    data = session.playercard.fields()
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
        self.writer, self.aid = writer, None

    def receive(self, part, command, message):
        if part == 0:
            self.writer.write(frame(0, 0, {"code": 0}))
            return
        head, body = message.get("header", {}), message.get("body", {})
        self.aid = head.get("aid", self.aid)
        payload = json.loads(base64.b64decode(body["payload"])) if body.get("payload") else None
        answer = self.answer(part, command, body.get("cmd", 0), payload)
        if (part, command) != (BASE, KEEP_ALIVE):
            gate.LOGF(f"social: {part}.{command} {body.get('cmd')} {str(payload)[:1500]} -> {str(answer)[:1500]}")
        self.writer.write(frame(part, command, {"header": {"rpcid": head.get("rpcid"), "errorcode": 0}, "body": {
            "cmd": body.get("cmd", 0) + 1, "errorcode": 0, "payload": base64.b64encode(json.dumps(answer).encode()).decode()}}))

    def answer(self, part, command, number, payload):
        if (part, command) == (BASE, LIST):
            return {"modules": [{"name": name, "main_cmd": main} for name, main in MODULES.items()]}
        if (part, command) == (BASE, USERS):
            return {"data": [user(aid) for aid in payload["aids"]]}
        if part == MODULES["svc-user"]:
            return {"client_info": user(self.aid)}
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
