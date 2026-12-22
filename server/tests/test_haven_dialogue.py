"""Exercise the optional Haven panel in new processes with disposable saves. -AA"""
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from unittest.mock import patch


def exercise(folder, phase):
    os.environ.update(DRGATE_DB=str(folder / "trial.json"), DRGATE_SPACENO="100101",
                      DRGATE_AVATAR="1", DRGATE_AVATAR_CLASS="PlayerAvatar")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import gate
    import walk
    from haven_dialogue import ATTACHING, TEXT, Panel, WORD, SIZE
    base = gate.GateSession
    mission = walk.install(gate, os.environ["LIGHTKEEPER_HAVEN_TRIAL"])
    assert len(mission.conversations[2]) == 13 and all(mission.guide_lines)
    buf = bytearray(SIZE)
    panel = gate.GateSession.panel = Panel(mission, buf)

    class TestPlayer(gate.GateSession):
        def __init__(self):
            self.guids = {}

        def call(self, *args):
            pass

        def log(self, *args):
            pass

    def capture_entry(self, method, *args, **kwargs):
        if method == "OnTeleportIn":
            self.entry = args[2]

    def move(i):
        xyz = mission.points[i].xyz
        vector = b"".join(struct.pack("<Bf", 8*j+5, v) for j, v in enumerate(xyz, 1))
        f = gate.pb_field
        body = f(1, s.avatar_id) + f(2, f(4, vector))
        s.game_message(struct.pack("<IH", len(body)+2, gate.GAME_SERVICE.index("update_pos_info")) + body)
        panel.tick()

    def press(seq=None):
        WORD.pack_into(buf, 4, panel.version if seq is None else seq)
        panel.tick()

    def caption():
        return buf[TEXT:].decode("utf-16-le").rstrip("\0")

    def run_step(i):
        move(i)
        for _ in range(len(mission.conversations[i])+1):
            press()
        assert s.progress()["step"] == i+1

    def login(role):
        gate.DB.avatars().setdefault(role, {"roleid":role, "name":"Tester", "prefabID":"test"})
        with patch.object(base, "entity_call", capture_entry):
            s.avatar_login(role)
        assert list(s.entry) == list(s.progress().get("position", gate.SPAWN))
        panel.tick()
        assert not caption()

    s = TestPlayer()
    login("101")
    if phase == "approach":
        move(2)
        assert mission.guide_lines[0] in caption()
        press()
        assert not s.progress()
        run_step(0)
        run_step(1)
        move(2)
        assert "F8" in caption() and mission.points[2].name in caption()
        for _ in range(30):
            panel.tick()
        assert s.progress().get("line", 0) == 0
        version = panel.version
        press()
        press(version)
        assert s.progress()["line"] == 1
        for _ in range(5):
            press()
        assert s.progress()["line"] == 6
        # Client-only restart while the old character and an input are pending.
        old_version = panel.version
        old_caption = caption()
        WORD.pack_into(buf, 4, old_version)
        WORD.pack_into(buf, ATTACHING, 1)
        panel.tick()
        assert not caption() and panel.session is None
        assert WORD.unpack_from(buf, ATTACHING)[0] == WORD.unpack_from(buf, 4)[0] == 0
        press(old_version)
        assert not caption() and s.progress()["line"] == 6
        login("101")
        move(2)
        assert caption() == old_caption
        press(old_version)
        assert s.progress()["line"] == 6
        move(4)
        press()
        assert s.progress()["line"] == 6
    elif phase == "resume":
        assert s.progress()["line"] == 6
        move(2)
        assert mission.conversations[2][5][1] in caption()
        with patch.object(gate.DB, "save", side_effect=OSError("test write failure")):
            press()
        assert s.progress()["line"] == 6 and "Save failed" in caption()
        for i in range(6,13):
            press()
            assert s.progress()["line"] == i+1
            assert mission.conversations[2][i][1] in caption()
        assert "Finish" in caption()
        press()
        assert mission.guide_lines[1] in caption()
        press()
        assert s.progress()["step"] == 3
    elif phase == "handoff":
        move(2)
        assert mission.guide_lines[1] in caption()
        run_step(3)
        run_step(4)
        assert s.progress()["unlocked"] == mission.reward
    elif phase == "complete":
        move(2)
        assert mission.guide_lines[2] in caption()
        old = s.progress()
        press()
        assert s.progress() == old
        # The next character may log in before the panel's first timer tick.
        WORD.pack_into(buf, ATTACHING, 1)
        login("102")
        assert panel.session is s and WORD.unpack_from(buf, ATTACHING)[0] == 0
        move(2)
        assert not s.progress() and mission.guide_lines[0] in caption()
    print("PASS", phase)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions enabled.")
    if len(sys.argv) == 1:
        with tempfile.TemporaryDirectory() as tmp:
            for phase in ("approach", "resume", "handoff", "complete"):
                run = subprocess.run([sys.executable, "-I", "-B", __file__, tmp, phase],
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), capture_output=True)
                if run.returncode:
                    raise RuntimeError(run.stderr.decode(errors="replace"))
                print(run.stdout.decode().strip())
    else:
        exercise(Path(sys.argv[1]), sys.argv[2])
