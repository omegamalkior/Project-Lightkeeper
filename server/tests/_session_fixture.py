"""Shared fixture for the server tests: the real modules, a real session, no transport.

The server's parts (rewards, combat, quests, season, relics, ...) reach each other through the
session, and upstream adds parts often. A hand-made ``SimpleNamespace`` session goes stale with
every new part, so the tests here use the real ``gate.GateSession`` instead: it is built exactly
as the server builds it, has no transport (nothing is sent, no socket, no window, no sound), and
what it would have sent is recorded.

Nothing here needs ``runtime/tables``: ``gate.game_table`` answers from the dict a test gives.

Importing this module puts ``server/`` at the end of ``sys.path`` (for ``from progress... import``
at the top of a test file; the server modules themselves come through ``use_server``).

API
---
``use_server(case, db_path=None, tables=None)`` -> the freshly imported ``gate`` module
    Call it from ``setUp``. For the length of the test it
    * hides ``DRGATE_*`` / ``LIGHTKEEPER_*`` from the environment and points ``DRGATE_DB`` at
      ``db_path`` (default: a file in a new temporary folder; ``case.db_path`` is set either way),
    * puts ``server/`` first on ``sys.path``,
    * drops every server module from ``sys.modules`` (the ``progress`` package is kept, so that
      exception classes imported at the top of a test file stay the same objects) and imports
      ``gate`` first - other entry points hit upstream's circular imports,
    * if ``tables`` is given, calls ``serve_tables`` with it.
    Everything is undone by ``case``'s cleanups. Other modules: ``import rewards`` after it.

``serve_tables(case, gate, tables)`` -> the same dict
    ``gate.game_table(name)`` returns ``tables[name]`` (``{}`` when absent). The dict is read at
    call time, so a test can change it later. Table-derived ``lru_cache`` values live in the
    freshly imported modules and die with them.

``make_session(gate, avatar=None, role=b"A", **parts)`` -> a ``gate.GateSession``
    A real session with every part of the merged server. ``session.avatar`` is ``avatar`` (the
    same object, e.g. ``gate.DB.avatars()["A"]``), ``session.avatar_id`` and ``entity_id`` are
    ``role``; he stands in Haven (``spaceno``), outside a dungeon, with ``weapons == {}``, as right
    after the login. Outgoing traffic is appended to ``session.sent`` as tuples
    ``(kind, *args)`` with kind one of ``entity_call``, ``set_attr``, ``set_props``, ``call``,
    ``log`` (see ``RECORDED``); ``session.sent_of(kind)`` lists the argument tuples of one kind and
    ``session.calls(name)`` the argument tuples of the ``entity_call``s of one client method.
    ``parts`` replace attributes after construction (``combat=Mock()``, ``avatar_id=b"B"``, ...).

``log_in(gate, roleid, **parts)`` -> a ``gate.GateSession`` after the real login
    ``make_session`` plus the server's own ``avatar_login(roleid)`` for a character saved in
    ``gate.DB``: every part has done its login step (characters, rewards, relics, weaponry, ...),
    ``session.weapons`` and ``session.characters.equips`` are filled, ``session.avatar`` is the
    saved character and ``session.avatar_id`` the id the login made. It stops at the door of the
    first place: ``enter_space`` is not run, its arguments are in ``session.entered``. The
    properties the player's entity was created with are ``session.login_props``. What the
    login sent is moved to ``session.login_sent``; ``session.sent`` starts empty. ``parts`` are
    set after the login.

``guard_saves(case, path=None)`` -> a ``SaveGuard``
    Watches ``os.replace`` onto the database file (default ``case.db_path``), which is how the
    store commits a save. ``guard.writes`` counts the saves that reached the file;
    ``guard.interrupt = True`` makes every save fail with ``OSError("before replace")`` (a full
    disk); ``guard.fail_on_write = n`` fails only the n-th save. ``guard.disk()`` is the file's
    ``avatars`` as saved.

``DiskStore(case, gate, avatars)``
    Writes ``{"avatars": avatars}`` to ``case.db_path``, opens it as the real ``gate.DB`` (a
    ``gate.GateDb``), saves once (the store adds its own fields) and starts a ``SaveGuard``.
    ``store.roles`` are the live avatars, ``store.saved`` the file's text, ``store.disk()`` its
    avatars, ``store.writes`` / ``store.interrupt`` / ``store.fail_on_write`` the guard's,
    ``store.save()`` saves, ``store.reopen()`` opens the file again as after a restart (sessions
    made before it hold stale avatars: make new ones).
    Note: the store writes nothing when a save would not change the file.

``FakeLoop`` / ``use_loop(case)`` -> a loop whose ``call_later`` only records
    ``loop.scheduled`` is a list of ``(delay, function, args)``; ``loop.run()`` calls what is
    due, in order. ``use_loop`` patches ``asyncio.get_running_loop`` to return it.
"""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

SERVER = Path(__file__).resolve().parents[1]
RECORDED = ("entity_call", "set_attr", "set_props", "call", "log", "list_append", "list_put", "list_pop",
            "set_map", "empty_map", "empty_list")
_KEPT = ("progress",)  # packages that stay loaded across tests
if str(SERVER) not in sys.path:  # so that a test file can say "from progress.game import ..." below its fixture import
    sys.path.append(str(SERVER))


def drop_server_modules():
    """Forget every module of server/ by name, also a stub another test left under that name."""
    names = {path.stem for path in SERVER.glob("*.py")}
    for name in list(sys.modules):
        if name in names and name.split(".")[0] not in _KEPT:
            del sys.modules[name]


def use_server(case, db_path=None, tables=None):
    if db_path is None:
        folder = Path(case.enterContext(tempfile.TemporaryDirectory())).resolve()
        db_path = folder / "characters.json"
    case.db_path = Path(db_path)
    case.enterContext(patch.dict(os.environ))
    for key in list(os.environ):
        if key.startswith(("DRGATE_", "LIGHTKEEPER_")):
            del os.environ[key]
    os.environ["DRGATE_DB"] = str(db_path)
    case.enterContext(patch.object(sys, "path", [str(SERVER), *sys.path]))
    case.enterContext(patch.dict(sys.modules))
    drop_server_modules()
    import gate
    gate.LOGF = lambda *args, **kwargs: None  # the server's own log line printer; tests read session.sent
    if tables is not None:
        serve_tables(case, gate, tables)
    return gate


def serve_tables(case, gate, tables):
    case.enterContext(patch.object(gate, "game_table", side_effect=lambda name: tables.get(name, {})))
    return tables


def make_session(gate, avatar=None, role=b"A", **parts):
    sent = []

    def recorder(kind):
        def record(self, *args, **kwargs):
            sent.append((kind, *args))
        record.__name__ = kind
        return record

    body = {kind: recorder(kind) for kind in RECORDED}
    body["sent_of"] = lambda self, kind: [entry[1:] for entry in sent if entry[0] == kind]
    body["calls"] = lambda self, name: [entry[2:] for entry in sent if entry[:2] == ("entity_call", name)]
    session = type("FakeSession", (gate.GateSession,), body)(
        SimpleNamespace(transport=None, sessions={}), ("127.0.0.1", 0), bytes(6))
    session.sent = sent
    session.avatar = {} if avatar is None else avatar
    session.avatar_id = session.entity_id = role
    session.guids[role] = 1
    # What the login and the first place set (avatar_login, enter_space): he stands in Haven, with no weapons yet
    session.weapons, session.spaceno, session.space_id, session.dungeon = {}, gate.DEFAULT_HAVEN_SPACE, "space", None
    for name, value in parts.items():
        setattr(session, name, value)
    return session


def log_in(gate, roleid, **parts):
    session = make_session(gate)
    session.entered = []
    session.enter_space = lambda *args, **kwargs: session.entered.append((args, kwargs))
    create = session.area_create

    def area_create(cls, props=None, eid=None):
        session.login_props = props
        return create(cls, props, eid)

    session.area_create = area_create
    session.avatar_login(str(roleid))
    del session.enter_space, session.area_create  # the real ones again
    session.guids.setdefault(session.avatar_id, 1)
    session.login_sent = list(session.sent)
    session.sent.clear()
    for name, value in parts.items():
        setattr(session, name, value)
    return session


class SaveGuard:
    def __init__(self, path):
        self.path, self.writes, self.interrupt, self.fail_on_write = Path(path).resolve(), 0, False, None
        self._replace = os.replace

    def replace(self, src, dst):
        primary = Path(dst).resolve() == self.path
        if primary and (self.interrupt or self.fail_on_write == self.writes + 1):
            raise OSError("before replace")
        self._replace(src, dst)
        if primary:
            self.writes += 1

    def disk(self):
        return json.loads(self.path.read_text(encoding="utf-8"))["avatars"]


def guard_saves(case, path=None):
    guard = SaveGuard(case.db_path if path is None else path)
    case.enterContext(patch.object(os, "replace", side_effect=guard.replace))
    return guard


class DiskStore:
    def __init__(self, case, gate, avatars):
        self.gate, self.path = gate, case.db_path
        self.path.write_text(json.dumps({"avatars": avatars}), encoding="utf-8")
        gate.DB = gate.GateDb(str(self.path))
        gate.DB.save()
        self.guard = guard_saves(case)

    roles = property(lambda self: self.gate.DB.data["avatars"])
    saved = property(lambda self: self.path.read_text(encoding="utf-8"))
    writes = property(lambda self: self.guard.writes)
    interrupt = property(lambda self: self.guard.interrupt,
                         lambda self, value: setattr(self.guard, "interrupt", value))
    fail_on_write = property(lambda self: self.guard.fail_on_write,
                             lambda self, value: setattr(self.guard, "fail_on_write", value))

    def disk(self):
        return self.guard.disk()

    def save(self):
        self.gate.DB.save()

    def reopen(self):
        self.gate.DB = self.gate.GateDb(str(self.path))


class FakeLoop:
    def __init__(self):
        self.scheduled = []

    def call_later(self, delay, function, *args):
        entry = (delay, function, args)
        self.scheduled.append(entry)
        return SimpleNamespace(cancel=lambda: entry in self.scheduled and self.scheduled.remove(entry),
                               cancelled=lambda: entry not in self.scheduled)

    def run(self):
        """Call everything that waits, earliest first (things scheduled meanwhile stay for the next run)."""
        due, self.scheduled = sorted(self.scheduled, key=lambda entry: entry[0]), []
        for _, function, args in due:
            function(*args)


def use_loop(case):
    loop = FakeLoop()
    case.enterContext(patch.object(asyncio, "get_running_loop", return_value=loop))
    return loop
