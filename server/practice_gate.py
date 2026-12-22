"""Exercise local target creation and hits through Lightkeeper's gate, without sockets.

Practice.Fire and Practice.Result belong only to this harness. They are not
known client methods and are never registered on the normal game server.
"""
import argparse
import os
from pathlib import Path
import sys
import tempfile


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    # gate initializes a character store on import. Never open a player's file.
    with tempfile.TemporaryDirectory() as scratch:
        os.environ["DRGATE_DB"] = str(Path(scratch) / "empty.json")
        os.environ["DRGATE_PROPS_IN"] = "aoi"
        import gate
else:
    import gate

import mpack
from practice import PracticeRange, read_layout


class OfflineEntities:
    """Use the existing entity methods, replacing only delivery with an outbox."""
    area_create = gate.GateSession.area_create
    entity_call = gate.GateSession.entity_call
    on_game_entity_method = gate.GateSession.on_game_entity_method

    def __init__(self):
        self.outbox = []
        self.guids = {}

    def log(self, message):
        pass

    def call(self, method, body):
        self.outbox.append((method, gate.pb_parse(body)))


class OfflineGate(OfflineEntities):
    def __init__(self, placement):
        super().__init__()
        self.target = PracticeRange(placement)
        self.target_id = self.area_create("DamageStatisticsStake", self.target.properties())

    def cs_Practice__Fire(self, eid, generation, shot, aim):
        if eid != self.target_id:
            return
        event, damage = self.target.fire(generation, shot, aim)
        self.entity_call("Practice.Result", shot, event, damage, self.target.properties(), eid=eid)

    def shoot(self, shot, aim):
        field = gate.pb_field
        request = (field(1, self.target_id) + field(3, field(1, b"Practice.Fire"))
                   + field(11, mpack.pack([self.target.generation, shot, aim])))
        count = len(self.outbox)
        self.on_game_entity_method(gate.pb_parse(request))
        if len(self.outbox) != count + 1:
            raise RuntimeError("Expected a single practice response")
        method, fields = self.outbox[-1]
        if method != "entity_method" or fields[1][0] != self.target_id:
            raise RuntimeError("Unexpected target response")
        return mpack.unpack(fields[11][0])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("layout", type=Path)
    args = parser.parse_args()
    local = OfflineGate(read_layout(args.layout))
    name, fields = local.outbox[0]
    if name != "area_create_entity" or fields[2][0] != local.target_id or 6 not in fields:
        raise RuntimeError("Missing practice spawn or properties")
    print("One offline spawn:", fields[1][0].decode())
    x, y, z = local.target.placement.position
    for n, aim in [(1, (x + 2 * local.target.radius, y, z)), (2, (x, y, z)), (2, (x, y, z))]:
        shot, event, damage, state = local.shoot(n, aim)
        print(f"Shot {shot}: {event}, damage {damage:g}, HP {state['hp']:g}, shield {state['shield']:g}")


if __name__ == "__main__":
    main()
