"""Simulated fights for tools/test_*.py: a real GateSession of the server without a client. The clock only moves when a test moves it, nothing is sent
or saved, and the game does not run. The numbers come from the tables of your own copy (runtime/tables, which tools/gamedata.py makes); another
folder with them can be given: python -I tools/test_perks.py D:\\somewhere\\tables"""
import os
import sys
import tempfile
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = os.path.join(ROOT, "server")
os.environ["DRGATE_DB"] = os.path.join(tempfile.mkdtemp(), "gate_db.json")  # not the player's own
sys.dont_write_bytecode = True
sys.path.insert(0, SERVER)
import gate  # noqa: E402

if len(sys.argv) > 1:
    gate.TABLES = os.path.abspath(sys.argv[1])
if not os.path.exists(os.path.join(gate.TABLES, "WeaponData.json")):
    sys.exit(f"No tables in {gate.TABLES}: tools/gamedata.py makes them from your own copy of the game.")
for function in vars(gate).values():
    if hasattr(function, "cache_clear"):
        function.cache_clear()
import combat  # noqa: E402

gate.DB.save = lambda *args, **kwargs: None
clock = [1000.0]
results = {True: 0, False: 0}


class Time:
    """The module time, with our own clock."""
    def __getattr__(self, name):
        return getattr(time, name)

    def monotonic(self):
        return clock[0]


for module in list(sys.modules.values()):
    if (getattr(module, "__file__", None) or "").startswith(SERVER) and getattr(module, "time", None) is time:
        module.time = Time()


def session(role="h104"):
    """Somebody who plays, without weapons, artifacts or talents."""
    protocol = types.SimpleNamespace(transport=types.SimpleNamespace(sendto=lambda *args: None))
    made = gate.GateSession(protocol, ("127.0.0.1", 1), bytes([127, 0, 0, 1, 0, 1]))
    for name in ("entity_call", "set_props", "set_attr", "show_ammo"):
        setattr(made, name, lambda *args, **kwargs: None)
    made.avatar = {"teamLevel": 60, "roleid": "1", "roles": {role: {}}}
    made.avatar_id, made.position = b"P" * 16, (0.0, 0.0, 0.0)
    made.characters.role = role
    made.dungeon, made.spaceno, made.back = None, 100101, None
    made.arrived = True  # he stands in the place: nothing hurts him on the way there
    return made


def check(name, got, want, tolerance=1e-6):
    good = abs(got - want) <= tolerance
    results[good] += 1
    if not good:
        print(f"FAILED {name}: {got}, not {want}")


def done():
    print(results[True], "passed,", results[False], "failed")
    sys.exit(results[False] > 0)
