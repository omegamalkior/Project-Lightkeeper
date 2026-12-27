"""The other players in a place (server/others.py) without the game: python -I tools/test_others.py [folder with the tables]"""
import os
import sys
import types

sys.path.append(os.path.dirname(os.path.abspath(__file__)))  # last: tools/dis.py is not the dis of Python
from simfight import done, gate, session
from simsocial import same

import others

proto = types.SimpleNamespace(transport=types.SimpleNamespace(sendto=lambda *args: None), sessions={})
now = [1000.0]
others.time = types.SimpleNamespace(monotonic=lambda: now[0])


def player(aid, at):
    one = session()
    for name in "set_props", "set_attr":  # the real ones
        delattr(one, name)
    one.proto, one.heard = proto, []
    one.call = lambda method, body=b"", quiet=False: one.heard.append((method, body))
    one.calls = []
    one.entity_call = lambda *args, eid=None: one.calls.append(args)
    one.avatar = {"roleid": aid}
    one.avatar_id, one.position, one.yaw = aid.encode() * 16, at, 0.0
    one.guids[one.avatar_id] = int(aid)
    one.arrived = one.settled = True
    one.space_id = "s" + aid
    one.last_seen = now[0]
    one.weapons = {"w1": {"weaponID": "aw1", "dyeColor": 3, "secret": 1}, "w2": {"weaponID": "aw2"}}
    one.others.login({"Equip_weaponUid": {"kinetic": "w1", "emptyhand": "aw00000", "energy": ""}, "Equip_showWeaponItems": {"emptyhand": {"weaponID": "aw00000"}}, "name": "P" + aid, "charid": 5, "aid": 1, "Dress_dressData": {"head": 1}, "Backpack_weaponData": {"secret": 1}, "Role_roleData": {"h1": {}}})
    proto.sessions[aid] = one
    return one


def tick(seconds=1.0):
    now[0] += seconds
    for one in list(proto.sessions.values()):
        one.others.tick(now[0])


def heard(one):
    got, one.heard = one.heard, []
    return got


def methods(one):
    return [method for method, _ in heard(one)]


def alive(*who):
    for one in who:
        one.last_seen = now[0]


a, b = player("1", (1.0, 2.0, 3.0)), player("2", (4.0, 5.0, 6.0))
tick()
same("they see each other", ([*a.others.shown], [*b.others.shown]), ([b.avatar_id], [a.avatar_id]))
(method, body), (then, _) = heard(a)
same("an entity, then where it is", (method, then), ("area_create_entity", "update_aoi_info"))
fields = gate.pb_parse(body)
same("of the class for others, with his own id", (fields[1][0], fields[2][0]), (b"Avatar", b.avatar_id))
same("with his name", b"P2" in body, True)
same("without what he owns", [word for word in (b"secret", b"Backpack_weaponData", b"Role_roleData") if word in body], [])
heard(b)
alive(a, b)
tick()
same("only once", (heard(a), heard(b)), ([], []))

# he moves
b.position, b.yaw = (7.0, 8.0, 9.0), 1.0
b.others.moved(4.5)
(method, body), = heard(a)
info = gate.pb_parse(gate.pb_parse(body)[1][0])
at = gate.pb_parse(info[4][0])
same("where he is", (method, info[1][0], [gate.pb_float(at[i][0]) for i in (1, 2, 3)], gate.pb_float(info[6][0])),
     ("update_aoi_info", a.guids[b.avatar_id], [7.0, 8.0, 9.0], 4.5))
same("he does not hear of himself", heard(b), [])

# he changes
b.set_props(b.avatar_id, {"Weapon_usingSlot": "energy", "Shop_money": 5})
(method, body), = heard(a)
same("a public property goes on, another one does not", (b"Weapon_usingSlot" in body, b"Shop_money" in body), (True, False))
b.set_attr(b.avatar_id, ["Dress_dressData", "body"], 7)
b.set_attr(b.avatar_id, ["Role_roleData", "h1", "level"], 7)
b.set_props(b.avatar_id, {"Shop_money": 6})
same("the same inside of one", methods(a), ["update_aoi_props"])
same("for those who come later", (b.others.public["Dress_dressData"], b.others.public["Weapon_usingSlot"]), ({"head": 1, "body": 7}, "energy"))
b.set_attr(b.avatar_id, ["Dress_dressData", "head"], None)
same("taken off", b.others.public["Dress_dressData"], {"body": 7})
heard(a), heard(b)

# his weapons
same("what others see of them", b.others.public["Equip_showWeaponItems"], {"kinetic": {"weaponID": "aw1", "dyeColor": 3}, "emptyhand": {"weaponID": "aw00000"}})
b.set_attr(b.avatar_id, ["Equip_weaponUid", "energy"], "w2")
same("another one", ([(b"aw2" in body, b"w2" in body) for _, body in heard(a)], b.others.public["Equip_weaponUid"]["energy"]), ([(True, True), (False, True)], "w2"))

b.set_attr(b.avatar_id, ["Equip_showWeaponItems", "hand"], {"weaponID": "rod", "dyeColor": 0}, gate.PROP_AMAP)
same("something else in his hand", ([b"rod" in body for _, body in heard(a)], b.others.public["Equip_showWeaponItems"]["hand"]["weaponID"]), ([True], "rod"))

# he does something
b.cs_State__Handle(b.avatar_id, 12, {"x": "y" * 5000})
b.cs_State__Handle(b.avatar_id, [1], {})
b.cs_State__Handle(b.avatar_id, 12, "text")
same("nonsense goes to nobody", a.calls, [])
b.cs_State__Handle(b.avatar_id, 12, {"x": 1})
b.cs_State__EnterState(b.avatar_id, "Sprint")
b.cs_State__LeaveState(b.avatar_id, "Sprint")
b.cs_State__HandleByList(b.avatar_id, [3, 4])
b.cs_State__EnterState(b.avatar_id, "Teleport", {})
b.cs_State__Handle(b.avatar_id, 329)
same("others see it, but not how he arrives", a.calls, [("State.HandleFromRPC", 12, {"x": 1}), ("State.EnterStateFromRPC", "Sprint", {}),
     ("State.LeaveStateFromRPC", "Sprint"), ("State.HandleFromRPC", 3), ("State.HandleFromRPC", 4)])
same("he himself does not", b.calls, [])

# the client has lost him
a.others.again(b.avatar_id)
same("gone, there, and where he is now", methods(a), ["update_aoi_guid", "area_create_entity", "update_aoi_info"])
same("nobody we show", a.others.again(b"x"), False)

# who is nearby
a.cs_Friend__ReqSpaceOtherAvatars(a.avatar_id)
same("nearby", a.calls.pop(), ("Friend.RespSpaceOtherAvatars", [["2", [7.0, 8.0, 9.0]]]))
a.calls.clear()

# he leaves, and nobody has noticed yet
b.spaceno = 7
b.others.reset()
b.others.moved(1.0)
b.set_props(b.avatar_id, {"Weapon_usingSlot": "kinetic"})
b.cs_State__Handle(b.avatar_id, 12, {})
same("nothing of him from another place", (heard(a), a.calls), ([], []))
a.others.again(b.avatar_id)
same("and he is not put back", (methods(a), a.others.shown), (["update_aoi_guid"], {}))
b.spaceno = a.spaceno
alive(a, b)
tick()
heard(a), heard(b)

# somewhere else, and back
b.spaceno = 7
alive(a, b)
tick()
same("he has left", (methods(a), a.others.shown, b.avatar_id in a.guids), (["update_aoi_guid"], {}, False))
b.others.moved(1.0)
same("and is not followed", heard(a), [])
b.spaceno, b.arrived = a.spaceno, False
alive(a, b)
tick()
same("not while he is loading", a.others.shown, {})
b.arrived = True
alive(a, b)
tick()
same("he is back", [*a.others.shown], [b.avatar_id])
a.dungeon, a.space_id, b.dungeon, b.space_id = 5, "x", 5, "y"
alive(a, b)
tick()
same("two missions", (a.others.shown, b.others.shown), ({}, {}))
a.dungeon = b.dungeon = None

# the connection
alive(a, b)
tick()
now[0] += 20
alive(a)
tick()
same("silent for too long", a.others.shown, {})
alive(a, b)
tick()
del proto.sessions["2"]
a.calls.clear()
a.cs_Friend__ReqSpaceOtherAvatars(a.avatar_id)
same("not nearby any more", a.calls.pop(), ("Friend.RespSpaceOtherAvatars", []))
heard(a)
a.others.again(b.avatar_id)
same("nor put back", methods(a), ["update_aoi_guid"])
alive(a)
tick()
same("the server has dropped him", a.others.shown, {})
again = player("1", (0.0, 0.0, 0.0))
proto.sessions = {"1": a, "1b": again}
alive(a, again)
tick()
same("nobody sees himself twice", (a.others.shown, again.others.shown), ({}, {}))

# the client drops everything when it travels
proto.sessions = {"1": a, "2": b}
alive(a, b)
tick()
heard(a)
a.others.reset()
same("nothing is sent for that", (heard(a), a.others.shown, b.avatar_id in a.guids), ([], {}, False))

# a second window gets another character
gate.DB.data["avatars"] = {aid: {"roleid": aid, "name": "P" + aid} for aid in ("1", "2")}
new = session()
new.proto, new.avatar = proto, {}
proto.sessions = {"1": a, "new": new}
real, gate.time = gate.time, types.SimpleNamespace(monotonic=lambda: now[0], time=lambda: 1.0)
alive(a)
same("the one that is free", [*new.free_characters()], ["2"])
proto.sessions["2"] = b
alive(a, b)
same("none is free", [*new.free_characters()], ["1", "2"])
now[0] += 20
same("both have gone", [*new.free_characters()], ["1", "2"])
gate.time = real

# two windows with the same character
first, second = player("1", (0.0, 0.0, 0.0)), player("1", (0.0, 0.0, 0.0))
proto.sessions = {"first": first, "second": second, "2": b}
alive(first, second, b)
tick()
same("before", first.avatar_id in b.others.shown, True)
first.avatar = gate.DB.avatars()["1"]
first.avatar["bag"] = {"gold": 1}
bag = first.avatar["bag"]
second.take_over("1")
second.avatar = gate.DB.avatars()["1"]
bag["gold"], first.avatar["name"] = 99, "late"  # a timer of the old session
same("what it does later is not saved", (gate.DB.avatars()["1"]["bag"], gate.DB.avatars()["1"]["name"]), ({"gold": 1}, "P1"))
second.avatar["bag"]["gold"] = 2
same("what the new one does is", gate.DB.avatars()["1"]["bag"], {"gold": 2})
same("whoever comes last has it", (first.over, second.over, b.over), (True, False, False))
seen_at, first.last_seen = first.last_seen, 1.0
first.datagram(b"x" * 40)
same("the other one is not heard any more", first.last_seen, 1.0)
first.last_seen = now[0]
second.avatar_id = b"S" * 16
second.guids[second.avatar_id] = 9
tick()
same("nor seen", [*b.others.shown], [second.avatar_id])
first.take_over("2")
same("another character is nobody's business", second.over, False)

# somebody who does not exist
os.environ["DRGATE_GHOST"] = "1"
proto.sessions = {"1": a}
alive(a)
tick()
same("a ghost", [one.others.public["name"] for one in a.others.shown.values()], ["Test Guardian"])
heard(a)
tick(0.1)
same("it walks", methods(a), ["update_aoi_info"])
done()
