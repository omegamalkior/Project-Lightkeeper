"""Synthetic geometry only. No user assets, saves, networking or GUI needed."""
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mpack
from practice import Placement, PracticeRange, read_layout


def stake():
    return {"Type": "DamageStatisticsStake", "Edit": {"isStartEntity": True},
            "Property": {"position": [2, -1, 8], "initHpRatio": 1, "initShieldRatio": 1}}


class PracticeTest(unittest.TestCase):
    def setUp(self):
        self.start = Placement((2, -1, 8), 1, 1)
        self.target = PracticeRange(self.start)

    def load(self, entities, binary=False):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ("layout.etsb" if binary else "layout.json")
            layout = {"Entities": entities}
            path.write_bytes(mpack.pack(layout) if binary else json.dumps(layout).encode())
            return read_layout(path)

    def test_load_one_active_target(self):
        inactive = stake()
        inactive["Edit"]["isStartEntity"] = False
        child = stake()
        child["Edit"]["parent"] = "other"
        for binary in (False, True):
            self.assertEqual(self.load({"a": inactive, "b": stake(), "c": child,
                                        "d": {"Type": "Monster"}}, binary), self.start)

    def test_reject_missing_ambiguous_or_malformed_stake(self):
        for data in ({}, {"a": stake(), "b": stake()}):
            with self.assertRaises(ValueError):
                self.load(data)
        for field, value in [("position", [0, 1]), ("position", [0, 1, 0]),
                             ("initHpRatio", float("nan")),
                             ("initHpRatio", 0), ("initShieldRatio", True),
                             ("initShieldRatio", 1.1)]:
            e = stake()
            e["Property"][field] = value
            with self.assertRaises(ValueError):
                self.load({"a": e})

    def test_hit_miss_replay_and_reset(self):
        t = self.target
        self.assertEqual(t.fire(1, 1, (2, -1, -8)), ("miss", 0))
        self.assertEqual(t.fire(1, 2, (3.01, -1, 8)), ("miss", 0))
        self.assertEqual(t.fire(1, 3, (1, -.5, 4)), ("hit", 30))
        self.assertEqual((t.shield, t.hp), (0, 95))
        self.assertEqual(t.fire(1, 3, (2, -1, 8)), ("duplicate", 0))
        self.assertEqual(t.fire(1, 1, (2, -1, 8)), ("duplicate", 0))
        t.spawn()
        self.assertEqual(t.fire(1, 4, (2, -1, 8)), ("stale", 0))
        self.assertEqual((t.shield, t.hp), (25, 100))
        self.assertEqual(t.fire(2, 1, (3, -1, 8)), ("hit", 30))

    def test_invalid_aim_does_not_consume_shot(self):
        for aim in [(1, 2, 0), (float("inf"), 2, 8), (0, 0)]:
            with self.assertRaises(ValueError):
                self.target.fire(1, 1, aim)
        self.assertEqual(self.target.last_shot, 0)

    def test_no_overkill_or_postmortem_damage(self):
        t = PracticeRange(Placement((2, -1, 8), .1, .2))
        self.assertEqual(t.fire(1, 1, (2, -1, 8)), ("destroyed", 15))
        self.assertEqual(t.fire(1, 2, (2, -1, 8)), ("down", 0))
        self.assertEqual((t.shield, t.hp), (0, 0))

    @unittest.skipUnless(sys.version_info >= (3, 14), "gate.py needs Python 3.14")
    def test_offline_gate_round_trip(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
                "DRGATE_DB": str(Path(folder) / "empty.json"), "DRGATE_PROPS_IN": "aoi"}):
            from practice_gate import OfflineGate, gate
            local = OfflineGate(self.start)
            self.assertEqual(len(local.outbox), 1)
            method, fields = local.outbox[0]
            self.assertEqual(method, "area_create_entity")
            self.assertEqual(fields[1][0], b"DamageStatisticsStake")
            self.assertEqual(fields[2][0], local.target_id)
            attrs = {}
            for item in gate.pb_parse(fields[6][0])[3]:
                row = gate.pb_parse(item)
                name = gate.pb_parse(row[2][0])[4][0].decode()
                if name in ("hp", "shield"):
                    attrs[name] = struct.unpack("<d", gate.pb_parse(row[3][0])[3][0])[0]
            self.assertEqual(attrs, {"hp": 100, "shield": 25})
            self.assertEqual(local.shoot(1, [5, -1, 8])[1:3], ["miss", 0])
            self.assertEqual(local.shoot(2, [2, -1, 8])[1:3], ["hit", 30])
            _, result, damage, state = local.shoot(2, [2, -1, 8])
            self.assertEqual((result, damage, state["hp"], state["shield"]),
                             ("duplicate", 0, 95, 0))
            self.assertEqual(len(local.guids), 1)


if __name__ == "__main__":
    unittest.main()
