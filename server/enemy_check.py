"""Offline entity integration test. All encounter events stay in this process."""
import math
import os
from pathlib import Path
import tempfile

from enemy import Encounter, approach
import mpack


def offline_world(patrol):
    # gate.py initializes a character store on import. Never load a user's save.
    with tempfile.TemporaryDirectory() as folder:
        from unittest.mock import patch
        with patch.dict(os.environ, {"DRGATE_DB": str(Path(folder) / "empty.json")}):
            from practice_gate import OfflineEntities, gate

    class Battle(OfflineEntities):
        def __init__(self):
            super().__init__()
            self.world = Encounter(patrol)
            self.player_id = self.area_create("PlayerAvatar", self.world.player.props())
            self.enemy_id = self.area_create("Monster", dict(
                self.world.enemy.props(), prefabID=patrol.prefab, aiType=patrol.ai_type))

        def cs_Offline__Shoot(self, eid, shot, aim):
            if eid == self.player_id:
                event, damage = self.world.shoot(shot, aim)
                self.entity_call("Offline.ShotResult", event, damage,
                                 self.world.snapshot(), eid=self.player_id)

        def fire(self, shot, aim):
            field = gate.pb_field
            request = (field(1, self.player_id) + field(3, field(1, b"Offline.Shoot"))
                       + field(11, mpack.pack([shot, aim])))
            previous = len(self.outbox)
            self.on_game_entity_method(gate.pb_parse(request))
            if len(self.outbox) != previous + 1:
                raise RuntimeError("Expected one local shot response")
            method, fields = self.outbox[-1]
            if method != "entity_method" or fields[1][0] != self.player_id:
                raise RuntimeError("Unexpected response")
            return mpack.unpack(fields[11][0])

    with patch.dict(os.environ, {"DRGATE_PROPS_IN": "aoi"}):
        return Battle()


def run(patrol):
    local = offline_world(patrol)
    world = local.world
    spawns = [fields[1][0] for name, fields in local.outbox if name == "area_create_entity"]
    if spawns != [b"PlayerAvatar", b"Monster"] or local.enemy_id == local.player_id:
        raise RuntimeError("Expected exactly one player and one enemy")
    print("Spawned a player and one enemy:", patrol.prefab)
    seen = set()
    for _ in range(3600):
        moving = world.visited >= len(patrol.route)
        world.step(approach(world) if moving else (0, 0))
        if not moving and (world.state != "patrol" or world.over):
            raise RuntimeError("Player detected before approach")
        if world.state not in seen:
            seen.add(world.state)
            print(f"{world.time:5.2f}s  {world.state}  waypoints reached: {world.visited}")
        if world.player.hp < 100:
            break
    if not {"patrol", "chase", "windup", "recover"} <= seen or world.player.hp >= 100:
        raise RuntimeError("Enemy never completed a damaging attack")
    print(f"Player HP {world.player.hp:g}, shield {world.player.shield:g}")
    x, _, z = world.enemy.position
    miss, amount, _ = local.fire(1, (x + world.radius * 2, z))
    if miss != "miss" or amount != 0:
        raise RuntimeError("Miss registered as damage")
    total = world.enemy.hp + world.enemy.shield
    for shot in range(2, 12):
        while world.reload and not world.over:
            world.step()
        x, _, z = world.enemy.position
        result, damage, state = local.fire(shot, (x, z))
        remaining = state["enemy"]["hp"] + state["enemy"]["shield"]
        if result != "hit" or damage <= 0 or not math.isclose(total - damage, remaining):
            raise RuntimeError("Damage mismatch")
        print(f"Shot {shot}: {damage:g} damage, enemy HP {state['enemy']['hp']:g}, "
              f"shield {state['enemy']['shield']:g}")
        total = remaining
        if world.over:
            break
    if world.state != "victory":
        raise RuntimeError("Encounter did not end")
    print("Offline victory")
