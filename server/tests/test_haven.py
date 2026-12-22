"""Run with python -I server/tests/test_haven.py ARCHIVE. No game or network. -AA"""
import os
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import time
import types
from unittest.mock import patch


def exercise(root, archive):
    server = root / "server"
    server.mkdir()
    for name in ("gate", "drserver", "mission", "mpack", "walk"):
        shutil.copyfile(Path(__file__).resolve().parents[1] / (name+".py"), server/(name+".py"))
    for key in tuple(os.environ):
        if key.startswith("DRGATE_"):
            del os.environ[key]
    os.environ["LIGHTKEEPER_HAVEN_TRIAL"] = archive
    sys.path.insert(0, str(server))
    if sys.version_info < (3, 14):
        from backports import zstd
        sys.modules["compression"] = types.SimpleNamespace(zstd=zstd)
    import drserver
    import mission
    gate = drserver.gate
    data = mission.load_archive(archive)
    assert data.lines == 23 and len(data.steps) == 5
    folder = root / "runtime" / "haven-dialogue"
    db, panel, advance = [folder/p for p in ("avatars.json", "panel.txt", "advance.txt")]
    assert Path(gate.DB.path) == db

    def login(uid=None):
        gate.DB = gate.GateDb(str(db))
        s = gate.GateSession(None, ("127.0.0.1", 0), bytes(6))
        s.log = lambda msg: None
        s.packets = []
        s.call = lambda name, body: s.packets.append((name, gate.pb_parse(body)))
        s.create_player_entity()
        s.login_reply()
        if uid is None:
            s.cs_ReqCreateAvatar(s.entity_id, "test", "Test", {})
        else:
            s.cs_ReqAvatarLogin(s.entity_id, uid)
        return s

    def move(point, outer=False):
        f = gate.pb_field
        vec = b"".join(struct.pack("<Bf",i*8+5,a) for i,a in enumerate(point,1))
        body = f(1,s.avatar_id) + f(2,f(4,vec))
        if outer:
            s.rpc(gate.SERVICE.index("update_pos_info"), body)
        else:
            s.game_message(struct.pack("<IH",2+len(body),gate.GAME_SERVICE.index("update_pos_info")) + body)
        s.last_seen = time.monotonic()
        s.keepalive()

    def press(ticket=None):
        ticket = ticket or panel.read_bytes()[:32]
        advance.write_bytes(ticket)
        s.keepalive()
        return ticket

    s = login()
    uid = s.role
    assert "Accept mission" in panel.read_text(encoding="utf-8")
    move(data.points[0].xyz)
    assert not s.interact(0) and not s.progress()
    before = db.read_bytes()
    with patch.object(gate.DB, "save", side_effect=OSError("test")):
        press()
    assert not s.progress() and db.read_bytes() == before
    s.keepalive()
    offer = press()
    accepted = db.read_bytes()
    assert s.progress() == {"step": 0}
    assert data.steps[0] in panel.read_text(encoding="utf-8")
    press(offer)
    assert not s.accept() and db.read_bytes() == accepted
    s = login(uid)
    assert s.progress() == {"step": 0} and s.position is None
    assert data.steps[0] in panel.read_text(encoding="utf-8")
    press()
    assert not s.interact(0) and not s.interact(1)
    move(data.points[0].xyz)
    assert "Confirm arrival" in panel.read_text(encoding="utf-8")
    old = panel.read_bytes()[:32]
    move((0,0,0))
    press(old)
    assert not s.interact(0) and db.read_bytes() == accepted
    for step, scene in enumerate(data.conversations):
        point = data.points[step].xyz
        move(point, step % 2)
        initial = s.progress()
        for _ in range(8):
            move(point)
        assert initial == s.progress() and "unlocked" not in initial
        for index, (actor, text) in enumerate(scene, 1):
            old = press()
            assert text in panel.read_text(encoding="utf-8")
            press(old)
            assert s.progress()["line"] == index
            s = login(uid)
            move(point)
            assert text in panel.read_text(encoding="utf-8")
            assert s.progress()["line"] == index and "unlocked" not in s.progress()
        if step == 4:
            before = db.read_bytes()
            with patch.object(gate.DB,"save",side_effect=OSError("test")):
                press()
            assert db.read_bytes() == before and "unlocked" not in s.progress()
            s.keepalive()
        old = press()
        assert s.progress()["step"] == step+1
        assert not s.accept()
        if step == 0:
            assert data.steps[1] in panel.read_text(encoding="utf-8")
        before = db.read_bytes()
        press(old)
        assert db.read_bytes() == before
        s = login(uid)
        last = [gate.mpack.unpack(f[11][0]) for m,f in s.packets if m=="entity_method"][-1]
        assert last[0] == 100101 and last[2] == s.progress()["position"]
    state = s.progress()
    assert state["unlocked"] == data.reward and state["target"] == data.target
    assert state["equipped"] and data.name in panel.read_text(encoding="utf-8")
    player = next(f for m,f in s.packets if m=="area_create_entity" and f[1]==[b"PlayerAvatar"])
    props = [gate.pb_parse(item) for item in gate.pb_parse(player[6][0])[3]]
    selected, = [gate.pb_parse(p[3][0])[1][0] for p in props
                 if gate.pb_parse(p[2][0])[4][0] == b"Reliquary_nowReliquaryID"]
    assert selected == data.reward
    press()
    s = login(uid)
    assert not s.progress()["equipped"] and s.progress()["unlocked"] == data.reward
    s = login()
    assert uid != s.role and not s.progress()
    assert "Accept mission" in panel.read_text(encoding="utf-8")
    press(offer)
    assert not s.progress()
    assert not (root/"runtime"/"gate_db.json").exists()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions must be enabled")
    with tempfile.TemporaryDirectory() as tmp:
        exercise(Path(tmp).resolve(), sys.argv[1])
    print("PASS: all checkpoints, reconnects, stale actions, rollback, selection and isolation")
