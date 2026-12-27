"""Characters that come from the live game, from recordings that the player has put into runtime/recordings (docs/recordings.md).

When the server starts, it brings over those that it does not have yet. tools/character.py reads the recordings, in a process of its own: that can
take a while, and the game can start in the meantime."""
import asyncio
import json
import os
import sys

import gate

TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "character.py")


def folder():
    return os.path.join(os.path.dirname(os.path.abspath(gate.DB.path)), "recordings")


def waiting():
    """The recordings that have not been looked at, or have changed since: (name, path, what says so)."""
    seen = gate.DB.data.get("recordings", {})
    for name in sorted(os.listdir(folder())):
        path = os.path.join(folder(), name)
        if name.lower().endswith(".zip") or os.path.isdir(path):
            state = [os.path.getsize(path), int(os.path.getmtime(path))]
            if seen.get(name) != state:
                yield name, path, state


async def look(path):
    """What character.py says about a recording: the character, or None. RuntimeError if it could not read it."""
    out = os.path.join(folder(), "character.tmp")
    process = await asyncio.create_subprocess_exec(sys.executable, "-I", "-X", "utf8", TOOL, path, "--out", out, stdin=asyncio.subprocess.DEVNULL,
                                                   stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    _, problem = await process.communicate()
    if process.returncode:
        raise RuntimeError((problem.decode("utf-8", "replace").strip().splitlines() or ["?"])[-1])
    with open(out, encoding="utf-8") as f:
        found = json.load(f)
    os.remove(out)
    return found


async def bring(log):
    os.makedirs(folder(), exist_ok=True)
    for name, path, state in list(waiting()):
        try:
            avatar = await look(path)
        except (OSError, RuntimeError, ValueError) as problem:  # such as names that are missing: another time
            log(f"recordings: {name}: {problem}")
            continue
        if avatar is None:
            log(f"recordings: there is no login in {name}")
        elif avatar["roleid"] in gate.DB.data["avatars"]:
            log(f"recordings: the character in {name} is here already")
        else:
            gate.DB.add_avatar(avatar)
            log(f"recordings: the character in {name} is here now")
        gate.DB.data.setdefault("recordings", {})[name] = state
        gate.DB.save()
