"""Cross-branch offline check. Supply the server folder from review/saves."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch


def exercise(folder, phase):
    from progress import Profile
    import haven_chest as chest
    from loot import ProfileRewards

    profile = Profile(folder)
    if phase == "earn":
        profile.register("one")
        profile.register("two")

    def credit(draft, amount):
        team = draft.system("demo_team")
        team["xp"] = team.get("xp", 0) + amount
        return True

    now = time.monotonic()
    player = chest.Visit("one", b"avatar", chest.HAVEN, now, now, chest.LANDING)
    store = ProfileRewards(profile, credit)
    page = bytearray(chest.PAGE.size)
    hud = chest.Chest(store, {1: player}, page)
    hud.tick()

    def click():
        chest.WORD.pack_into(page, 4, hud.version)
        hud.tick()

    if phase == "earn":
        assert hud.state[1] == chest.READY
        with patch.object(os, "replace", side_effect=OSError("simulated write failure")):
            click()
        assert hud.state[1] == chest.RETRY
        assert not Profile(folder).read("one").claimed("loot", chest.RECEIPT)
        click()
    assert hud.state[1:] == (chest.OPENED, chest.XP)
    before = profile.path.read_bytes()
    for _ in range(20):
        click()
    assert not store.award("one", chest.RECEIPT, chest.XP)
    assert profile.path.read_bytes() == before
    assert profile.read("one").system("demo_team")["xp"] == chest.XP
    assert not profile.read("two").claimed("loot", chest.RECEIPT)


def verify_closed_profile(folder, previous):
    """Read the same on-disk profile after every child exits, including the first."""
    from progress import Profile
    import haven_chest as chest

    profile = Profile(folder)
    saved = profile.path.read_bytes()
    if previous is not None and saved != previous:
        raise AssertionError("The saved profile changed across a restart or retry")
    owner = profile.read("one")
    other = profile.read("two")
    assert owner.claimed("loot", chest.RECEIPT)
    assert owner.system("loot").get(chest.RECEIPT) == chest.XP
    assert owner.system("demo_team").get("xp") == chest.XP
    assert not other.claimed("loot", chest.RECEIPT)
    assert not other.system("loot") and not other.system("demo_team")
    return saved


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) not in (2, 4):
        raise SystemExit("Run without -O and pass the server directory from review/saves")
    server = Path(sys.argv[1]).resolve()
    if not (server / "progress" / "__init__.py").is_file():
        raise SystemExit("Expected server/progress from review/saves")
    sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(server)]
    if len(sys.argv) == 4:
        exercise(Path(sys.argv[2]), sys.argv[3])
    else:
        with tempfile.TemporaryDirectory() as folder:
            previous = None
            for phase in ("earn", "restart", "restart"):
                subprocess.run([sys.executable, "-I", "-B", __file__, str(server), folder, phase],
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=True)
                previous = verify_closed_profile(folder, previous)
                print(phase, "verified on disk", flush=True)
        print("Offline fixture passed. One reward and two byte-identical restarts.")
