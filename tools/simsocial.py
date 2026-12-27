"""The client's side of the social service, for tools/test_friends.py and tools/test_chat.py: several players connected over loopback, with
questions as the client's scripts write them."""
import asyncio
import base64
import json

from simfight import check, gate, session

import friends
import social

SAF, USERS, IGC = (social.MODULES[name] for name in ("saf", "svc-user", "igc"))


def same(name, got, want):
    if got != want:
        print(f"  {name}: {got!r}, not {want!r}")
    check(name, got == want, True)


def character(aid, name, there=True):
    """Somebody with a character here; `there`: who is on the game server as well."""
    who = session()
    who.avatar.update(roleid=aid, name=name)
    who.avatar_id = name.encode()
    gate.DB.data["avatars"][aid] = who.avatar
    if there:
        social.sessions[aid] = who


class Player:
    """The client's side of a connection."""
    def __init__(self, aid):
        self.aid, self.pushes, self.heads = aid, [], []

    async def enter(self, port):
        self.reader, self.writer = await asyncio.open_connection("127.0.0.1", port)
        await self.reader.readexactly(12)
        self.writer.write(bytes([10, 0, 0, 0, 0, 0, 0, 0, 0, 0]))
        same("the login says who he is", (await self.ask(USERS, 1, {}))["client_info"]["aid"], self.aid)
        return self

    async def read(self):
        size, part, command = social.HEAD.unpack(await asyncio.wait_for(self.reader.readexactly(social.HEAD.size), 5))
        return part, json.loads(await self.reader.readexactly(size - social.HEAD.size))

    async def ask(self, part, command, payload, aid=None, number=1):
        """The answer, or the number of the error. What is pushed before it is kept."""
        self.writer.write(social.frame(part, number, {"header": {"rpcid": "7", "aid": aid or self.aid}, "body": {
            "cmd": command, "payload": base64.b64encode(json.dumps(payload).encode()).decode()}}))
        while True:
            _, found = await self.read()
            said = json.loads(base64.b64decode(found["body"]["payload"]))
            if found["header"]["rpcid"] == "7":
                same("the answer belongs to the question", found["body"]["cmd"], command + 1)
                return found["header"]["errorcode"] or said
            self.heads.append(found["header"])
            self.pushes.append((found["body"]["cmd"], said))

    async def told(self):
        """What he has been told since the last time."""
        await self.ask(USERS, social.NOW, {})  # everything before the answer has come by then
        found, self.pushes = self.pushes, []
        return found

    async def saf(self, command, **payload):
        return await self.ask(SAF, command, payload)

    async def friends(self):
        found = await self.saf(friends.LIST, cursor=0, limit=100)
        same("total", found["total"], len(found["friends"]))
        return [one["aid"] for one in found["friends"]]

    async def ended(self):
        try:
            await self.read()
            return False
        except (asyncio.IncompleteReadError, ConnectionError):
            return True

    async def leave(self):
        self.writer.close()
        await asyncio.sleep(0.05)
