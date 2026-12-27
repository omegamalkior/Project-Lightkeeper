"""Fixtures for the server tests from test_q on: one fresh set of server modules, and a real GateSession without a wire.

The session parts change with every upstream release (season, strikes, nine, relics, ...). A hand-made fake session goes
stale each time; a real `GateSession` has every part the merged code touches. Nothing here needs runtime/tables, a
network, a window or sound: a missing table reads as empty (gate.game_table), and what the session would send is
recorded in `session.sent`."""
from pathlib import Path
import sys
from types import SimpleNamespace

SERVER = Path(__file__).resolve().parents[1]


def forget_server_modules():
    """Drop every imported module of server/ from sys.modules. Call it inside `patch.dict(sys.modules)`: the next
    `import gate` then binds all server modules to one another (one gate, one store, one set of table caches), and the
    modules other test files imported come back when the patch ends. The `progress` package holds no state and stays."""
    for name, module in list(sys.modules.items()):
        file = getattr(module, "__file__", None)
        if file and Path(file).parent == SERVER:
            del sys.modules[name]


def wire_free_session(gate, avatar=None, avatar_id=b"avatar1"):
    """A real GateSession that sends nothing. avatar: the saved record he plays (he is logged in as avatar_id then).
    Messages for the client are kept in session.sent as (kind, args) with kind "entity_call", "set_props", "set_attr",
    "set_map" or "call"; replace any of those methods (or `log`) with a Mock when a test wants to look closer."""
    session = gate.GateSession(SimpleNamespace(transport=None, sessions={}), ("127.0.0.1", 0), bytes(6))
    session.sent = sent = []
    session.logged = logged = []
    session.log = logged.append
    session.entity_id = b"account"
    session.call = lambda method, body=b"", quiet=False: sent.append(("call", (method,)))
    session.entity_call = lambda name, *args, eid=None: sent.append(("entity_call", (name, *args)))
    session.set_props = lambda eid, props: sent.append(("set_props", (eid, props)))
    session.set_attr = lambda eid, path, value, oper=None: sent.append(("set_attr", (eid, path, value)))
    session.set_map = lambda eid, name, value: sent.append(("set_map", (eid, name, value)))
    session.weapons = {}
    session.spaceno = session.dungeon = session.space_id = None
    if avatar is not None:
        session.avatar, session.avatar_id = avatar, avatar_id
        session.guids[avatar_id] = 2
    session.guids[session.entity_id] = 1
    return session


def names(sent, kind="entity_call"):
    """The first argument of each recorded message of a kind: the client methods called, in order."""
    return [args[0] for what, args in sent if what == kind]
