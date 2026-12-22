"""Synthetic checks for the map-to-event handoff. No account or client needed."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from event_schedule import Event, EventBoard, instant
from event_world import MapProgress


ORIGIN = "2026-01-01T00:00:00Z"
T = instant(ORIGIN)
WINDOW = dict(id="short", start=ORIGIN, period=30, duration=15, modes=["First", "Second"],
              limit=1, maps=[100101])
INDEX = {"SetSpaceChangeFinished": 41, "Space.OnTeleportDone": 42, "OnTeleportOut": 43}


def signal(method, actor="avatar", peer="local", outgoing=False, args=""):
    direction = "->" if outgoing else "<-"
    return f"[gate {peer}] {direction} {actor}.{method}({args})"


def travel(dest=100101):
    return signal("OnTeleportIn", outgoing=True, args=f"{dest}, 0")


class TransferTests(unittest.TestCase):
    def test_event_maps_must_be_space_numbers(self):
        for value in [[], [True], [0], [-1], ["100101"], [1, 1], [None], {"id": 1}, [2**31]]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                Event.parse(dict(WINDOW, maps=value))
        self.assertEqual(Event.parse(dict(WINDOW, maps=[2, 3])).maps, (2, 3))

    def test_empty_picker_clock_and_requests_are_not_entry(self):
        p = MapProgress()
        for line in ["GET /viper.txt", "GET /sdk/server_time", "No server selected",
                     "error 10050", signal("Space.OnTeleportDone"),
                     "[gate local] <- game update_pos_info (15 bytes)",
                     signal("Note", args=travel())]:
            self.assertFalse(p.observe(line))
        self.assertEqual((p.stage, p.map_id), ("preview", None))

    def test_same_player_and_order_required(self):
        p = MapProgress()
        self.assertTrue(p.observe(travel()))
        self.assertFalse(p.observe(signal("Space.OnTeleportDone")))
        self.assertFalse(p.observe(signal("SetSpaceChangeFinished", actor="other")))
        self.assertFalse(p.observe(signal("SetSpaceChangeFinished", peer="another")))
        self.assertFalse(p.observe(signal("SetSpaceChangeFinished", outgoing=True)))
        self.assertEqual(p.stage, "travelling")
        self.assertTrue(p.observe(signal("SetSpaceChangeFinished")))
        self.assertFalse(p.observe(signal("Space.OnTeleportDone", actor="other")))
        self.assertTrue(p.observe(signal("Space.OnTeleportDone")))
        self.assertEqual(p.stage, "in_map")
        self.assertTrue(p.observe(travel(123)))
        self.assertEqual(p.stage, "travelling")
        self.assertFalse(p.observe(signal("Space.OnTeleportDone")))
        self.assertTrue(p.observe(travel(0)))
        self.assertEqual((p.stage, p.map_id), ("preview", None))

    def test_named_and_indexed_signals_and_departure(self):
        p = MapProgress(INDEX.__getitem__)
        for message in [travel(), signal("#41"), signal("#42")]:
            self.assertTrue(p.observe(message))
        self.assertEqual(p.stage, "in_map")
        self.assertFalse(p.observe(signal("Space.OnTeleportDone")))
        self.assertTrue(p.observe(signal("#43", outgoing=True)))
        self.assertIsNone(p.map_id)
        self.assertIsNone(p.origin)

    def test_stale_presence_and_other_players(self):
        p = MapProgress()
        with patch("event_world.time.monotonic", return_value=100) as clock:
            for message in [travel(), signal("#41"), signal("SetSpaceChangeFinished"),
                            signal("Space.OnTeleportDone")]:
                p.observe(message)
            self.assertEqual(p.stage, "in_map")
            clock.return_value = 150
            p.observe("[gate local] <- game update_pos_info (10 bytes)")
            clock.return_value = 200
            p.observe("[gate other] <- game update_pos_info (10 bytes)")
            self.assertEqual(p.remaining(), 40)
            clock.return_value = 240
            self.assertTrue(p.expire())
            self.assertEqual(p.stage, "preview")
            self.assertFalse(p.observe(signal("Space.OnTeleportDone")))


class EventHandoffTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.file = self.folder / "demo.json"
        other = dict(WINDOW, id="other", modes=["Other destination"], maps=[200202])
        self.file.write_text(json.dumps([WINDOW, other]), encoding="utf-8")
        self.log = []
        self.board = self.open()

    def open(self):
        b = EventBoard(self.file, self.folder, self.log.append, INDEX.__getitem__)
        self.addCleanup(b.close)
        return b

    def caption(self):
        return self.board.output.read_text(encoding="utf-8").splitlines()[1]

    async def test_arrival_after_reset_shows_current_window_only(self):
        b = self.board
        b.tick("startup", T)
        self.assertIn("Preview", self.caption())
        self.assertFalse(b.previous["short"]["on_map"])
        with patch("event_schedule.time.time", return_value=T+1):
            b.gate_log(travel())
            await asyncio.sleep(0)
        self.assertIn("Loading map", self.caption())
        self.assertFalse(b.previous["short"]["on_map"])
        with patch("event_schedule.time.time", return_value=T+30):
            b.gate_log(signal("#41"))
            b.gate_log(signal("Space.OnTeleportDone"))
            await asyncio.sleep(0)
        self.assertIn("Map 100101 / Second", self.caption())
        self.assertNotIn("Other destination", self.caption())
        self.assertTrue(b.previous["short"]["on_map"])
        self.assertFalse(b.previous["other"]["on_map"])
        self.assertIn(signal("#41"), self.log)
        with b.schedule.db:
            self.assertEqual(b.schedule.db.execute("SELECT COUNT(*) FROM receipts").fetchone()[0], 0)
        b.tick("timer", T+45)
        self.assertIn("No events active", self.caption())
        with patch("event_schedule.time.time", return_value=T+60):
            b.gate_log(travel(200202))
            b.gate_log(signal("#41"))
            b.gate_log(signal("#42"))
            await asyncio.sleep(0)
        self.assertIn("Map 200202 / Other destination", self.caption())
        self.assertNotIn("First", self.caption())

    async def test_displays_never_authorize_entries_or_persist_a_map(self):
        b = self.board
        with patch("event_schedule.time.time", return_value=T):
            for message in [travel(), signal("#41"), signal("#42")]:
                b.gate_log(message)
            await asyncio.sleep(0)
        self.assertTrue(b.previous["short"]["on_map"])
        for given in (None, True, "100101", 200202):
            self.assertFalse(b.schedule.claim("short", T, "p", "r", T, map_id=given))
        self.assertTrue(b.schedule.claim("short", T, "p", "r", T, map_id=100101))
        b.close()
        b = self.open()
        b.tick("startup", T+1)
        self.assertIsNone(b.previous["short"]["map_id"])
        self.assertFalse(b.previous["short"]["on_map"])
        self.assertFalse(b.schedule.claim("short", T, "p", "r", T+1, map_id=100101))
        self.assertFalse(b.schedule.claim("short", T, "p", "new", T+15, map_id=100101))

    async def test_transfer_keeps_calendar_for_other_maps_current(self):
        b = self.board
        b.schedule.events["other"] = Event.parse(dict(
            WINDOW, id="other", duration=7, modes=["Elsewhere"], maps=[200202]))
        with patch("event_schedule.time.time", return_value=T):
            for message in [travel(), signal("#41"), signal("#42")]:
                b.gate_log(message)
            await asyncio.sleep(0)
        self.assertEqual(b.refresh(T, "timer"), T+7)
        self.assertIn("00:00:15Z", self.caption())
        b.tick("timer", T+7)
        self.assertEqual(b.previous["other"]["phase"], "between")
        self.assertEqual(b.previous["short"]["phase"], "active")
        self.assertNotIn("Elsewhere", self.caption())

    async def test_clock_can_keep_running_after_map_contact_expires(self):
        b = self.board
        with patch.object(MapProgress, "TIMEOUT", 5), patch("event_schedule.time.time", return_value=T):
            for message in [travel(), signal("#41"), signal("#42")]:
                b.gate_log(message)
            await asyncio.sleep(0)
            self.assertLessEqual(int(b.output.read_text().splitlines()[0]), T+5)
            b.progress.expires = 0
            b.tick("client", T+6)
        self.assertEqual(b.previous["short"]["map_stage"], "preview")
        self.assertEqual(b.previous["short"]["phase"], "active")
        self.assertIn("Preview", self.caption())


if __name__ == "__main__":
    unittest.main()
