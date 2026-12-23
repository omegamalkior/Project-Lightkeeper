"""Offline boundary check for the current quest writer, peer resolver and ordered display.

python -I -B tools/check_waypoint_boundary.py MAIN MISSION_LIST JOURNAL
Use trusted local checkouts. Only synthetic objectives are loaded. -A
"""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import SimpleNamespace
import sys


def open_source(path, name):
    spec = spec_from_file_location(name, path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check(main, mission_list, journal):
    review = Path(__file__).resolve().parents[1]
    tests = mission_list / "server" / "tests"
    sys.path[:0] = [str(tests), str(tests.parent)]
    import test_ikora_flow as fixture
    ordering = open_source(review / "tools" / "check_waypoint_order.py", "qa_order")
    selection = open_source(review / "tools" / "check_waypoint_selection.py", "qa_selection")
    native = selection.load_quests(main)
    alternative = open_source(journal / "server" / "ikora_journal.py", "fallback_journal")

    class Local(native.Handlers):
        pass

    gate = SimpleNamespace(GateSession=Local)
    alternative.install(gate)
    assert gate.GateSession is Local, "fallback replaced native quest handling"
    assert gate.GateSession.cs_Task__TryFinishTaskNode is native.Handlers.cs_Task__TryFinishTaskNode

    peer = fixture.FlowTests()
    peer.setUp()
    peer.arrival_data()
    second = peer.nodes["join"]
    second["Type"] = "TaskTargetPos"
    second["Param"] = dict(peer.nodes["talk"]["Param"], idx=7)
    native.script = {fixture.TASK: peer.flow}.get
    state = {"node": "talk", "done": []}
    dummy = SimpleNamespace(avatar={"quests": {str(fixture.TASK): state}})
    writer = native.Quests(dummy)
    view = ordering.Guidance(peer.flow, fixture)

    def subscribe():
        return view.select({fixture.TASK: writer.record(fixture.TASK)})

    old = subscribe()
    view.receive(old, 9, ordering.sample(12))
    assert view.marker and view.marker.step.node == "talk" and view.marker.center[0] == 12, "missing initial target"
    writer.leave_node(fixture.TASK)
    assert state == {"node": "join", "done": [2]}
    current = subscribe()
    assert view.marker is None
    view.receive(old, 10, ordering.sample(1))
    assert view.marker is None
    view.receive(current, 0, ordering.sample(42))
    assert view.marker and view.marker.step.node == "join" and view.marker.center[0] == 42
    view.receive(old, 11, {})
    assert view.marker and view.marker.center[0] == 42
    view.receive(current, 1, {})
    view.receive(current, 1, ordering.sample(99))
    assert view.marker is None
    view.receive(current, 2, ordering.sample(43))
    assert view.marker and view.marker.center[0] == 43
    print("PASS server handler retained, position 12, step change, late position ignored, position 42,")
    print("     late removal ignored, missing target clears, equal sequence stays clear, position 43")


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 4:
        raise SystemExit(__doc__)
    check(*(Path(p).resolve() for p in sys.argv[1:]))
