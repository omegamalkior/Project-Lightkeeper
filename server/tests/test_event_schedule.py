"""Run from the repository root with python -I -m unittest discover -s server/tests."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from _session_fixture import use_server

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from event_schedule import Event, EventBoard, Schedule, instant, read_calendar, utc


DAILY = dict(id="daily", start="2026-01-01T04:00:00-08:00", modes=["A", "B", "C"],
             period=86400, limit=2)
T = instant(DAILY["start"])
DAY = DAILY["period"]


class CalendarTests(unittest.TestCase):
    def test_time_zones_and_date_boundary(self):
        self.assertEqual(utc(T), "2026-01-01 12:00:00Z")
        self.assertEqual(instant("2026-01-02T00:00:00+12:00"), T)
        self.assertEqual(instant("2026-01-01T17:30:00+05:30"), T)
        for value in ["2026-01-01", "2026-01-01T04:00:00", "2026-02-29T00:00:00Z",
                      "2026-01-01T12:00:00-00:60", "1969-12-31T23:59:59Z", 0]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                instant(value)

    def test_start_rotation_missed_days_and_expiry(self):
        event = Event.parse(dict(DAILY, end="2026-01-10T12:00:05Z"))
        self.assertEqual(event.at(T-1), dict(id="daily", phase="upcoming", next=T))
        for delta, mode in [(0, "A"), (DAY-1, "A"), (DAY, "B"), (8*DAY, "C"), (9*DAY, "A")]:
            self.assertEqual(event.at(T+delta)["mode"], mode)
        self.assertEqual(event.at(T+9*DAY)["next"], T+9*DAY+5)
        self.assertEqual(event.at(T+9*DAY+5), dict(id="daily", phase="expired", next=None))

    def test_short_weekly_windows_and_final_gap(self):
        e = Event.parse(dict(DAILY, period=7*DAY, duration=60, end="2026-01-10T12:00:00Z"))
        self.assertEqual(e.at(T+59)["phase"], "active")
        self.assertEqual(e.at(T+60), dict(id="daily", phase="between", next=T+7*DAY))
        self.assertEqual(e.at(T+7*DAY)["mode"], "B")
        self.assertEqual(e.at(T+7*DAY+60)["next"], T+9*DAY)
        self.assertEqual(e.at(T+9*DAY)["phase"], "expired")

    def test_single_window(self):
        e = Event.parse(dict(id="once", start=DAILY["start"], modes=["Special"],
                             end="2026-01-01T12:00:01Z"))
        self.assertEqual(e.at(T)["next"], T+1)
        self.assertEqual(e.at(T+1)["phase"], "expired")

    def test_invalid_configuration(self):
        for change in [dict(limit=True), dict(period=0), dict(duration=DAY+1),
                       dict(period=2.1), dict(end=DAILY["start"]), dict(id="no space"),
                       dict(modes=[]), dict(modes=["\n"]), dict(modess=["typo"])]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                Event.parse(dict(DAILY, **change))
        with self.assertRaises(ValueError):
            Event.parse(dict(id="forever", start=DAILY["start"], modes=["X"]))

    def test_input_file_and_duplicates(self):
        sample = Path(__file__).resolve().parents[2] / "docs" / "offline-events.json"
        self.assertTrue(read_calendar(sample))
        with tempfile.TemporaryDirectory() as d:
            calendar = Path(d) / "input.json"
            for value in ([], {}, [DAILY, DAILY]):
                calendar.write_text(json.dumps(value), encoding="utf-8")
                with self.assertRaises(ValueError):
                    read_calendar(calendar)


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / "events.sqlite"
        self.events = [Event.parse(DAILY), Event.parse(dict(DAILY, id="other")),
                       Event.parse(dict(DAILY, id="short", duration=2, limit=1)),
                       Event.parse(dict(id="display", start=DAILY["start"], modes=["A"], period=DAY))]

    def open(self):
        schedule = Schedule(self.events, self.db)
        self.addCleanup(schedule.close)
        return schedule

    def test_restart_and_retry_across_reset(self):
        a = self.open()
        self.assertFalse(a.claim("daily", T, "p1", "a", T-1))
        self.assertTrue(a.claim("daily", T, "p1", "a", T))
        a.close()
        b = self.open()
        self.assertFalse(b.claim("daily", T, "p1", "a", T+1))
        self.assertTrue(b.claim("daily", T, "p1", "b", T+1))
        self.assertFalse(b.claim("daily", T, "p1", "c", T+2))
        self.assertTrue(b.claim("daily", T, "p2", "a", T+2))
        self.assertTrue(b.claim("other", T, "p1", "a", T+2))
        self.assertFalse(b.claim("daily", T, "p1", "d", T+DAY))
        self.assertFalse(b.claim("daily", T+DAY, "p1", "a", T+DAY))
        self.assertTrue(b.claim("daily", T+DAY, "p1", "d", T+DAY))

    def test_gap_expiry_and_rollback(self):
        a = self.open()
        self.assertFalse(a.claim("display", T, "p", "r", T))
        self.assertFalse(a.claim("short", T, "p", "r", T+2))
        a.snapshot(T+10*DAY)
        a.close()
        b = self.open()
        self.assertEqual(b.snapshot(T)[0]["opened"], T+10*DAY)
        self.assertFalse(b.claim("short", T, "p", "r", T))
        self.assertFalse(b.claim("short", T+10*DAY, "p", "r", T))
        self.assertTrue(b.claim("short", T+10*DAY, "p", "r", T+10*DAY))

    def test_reject_bad_clock_and_receipt(self):
        s = self.open()
        for value in [True, 0.1, -4, "2031", None, 10**30]:
            with self.assertRaises(ValueError):
                s.snapshot(value)
        for opened, owner, req in [(None, "p", "r"), (T, "", "r"), (T, "p", " ")]:
            with self.assertRaises(ValueError):
                s.claim("daily", opened, owner, req, T)
        self.assertTrue(s.claim("daily", T, "p", "r", T))

    def test_write_failure_rolls_back_clock_and_receipt(self):
        s = self.open()
        s.db.execute("CREATE TRIGGER fail BEFORE INSERT ON receipts BEGIN SELECT RAISE(ABORT,'fail'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            s.claim("daily", T+DAY, "p", "r", T+DAY)
        s.db.execute("DROP TRIGGER fail")
        self.assertTrue(s.claim("daily", T, "p", "r", T))

    def test_simultaneous_callers_share_one_limit(self):
        self.open()
        start = threading.Barrier(4, timeout=30)

        def consume(n):
            s = Schedule(self.events, self.db)
            try:
                start.wait()
                return s.claim("short", T, "p", str(n), T)
            finally:
                s.close()

        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(sum(pool.map(consume, range(4))), 1)

    def test_corrupt_database_closes_handle_on_init_failure(self):
        bad = Path(self.temp.name) / "corrupt.sqlite"
        bad.write_bytes(b"not a sqlite file" * 8)
        with self.assertRaises(sqlite3.DatabaseError):
            Schedule(self.events, bad)
        bad.unlink()

    def test_snapshot_same_second_and_rollback_skip_writes(self):
        a = self.open()
        b = self.open()
        a.snapshot(T)
        changes_before = a.db.total_changes
        self.assertEqual(a.snapshot(T)[0]["opened"], T)
        self.assertEqual(a.snapshot(T - 60)[0]["opened"], T)
        self.assertEqual(a.db.total_changes, changes_before)
        b.snapshot(T + DAY)
        self.assertEqual(a.snapshot(T)[0]["opened"], T + DAY)
        self.assertEqual(a.db.total_changes, changes_before)


class BoardTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        file = self.folder / "calendar.json"
        file.write_text(json.dumps([dict(DAILY, modes=["North", "South"])]), encoding="utf-8")
        self.lines = []
        self.board = EventBoard(file, self.folder, self.lines.append)
        self.addCleanup(self.board.close)

    async def test_caption_expiry_next_boundary_and_cleanup(self):
        b = self.board
        b.tick("startup", T-1)
        first = b.handle
        self.assertEqual(b.output.read_text(encoding="utf-8").splitlines(),
                         [str(T), "No events active  /  next " + utc(T)])
        b.tick("client", T)
        self.assertTrue(first.cancelled())
        self.assertIn("North", b.output.read_text(encoding="utf-8"))
        self.assertTrue(any("client clock checked" in line for line in self.lines))
        b.tick("timer", T+DAY)
        self.assertIn("South", b.output.read_text(encoding="utf-8"))
        self.assertEqual(int(b.output.read_text(encoding="utf-8").splitlines()[0]), T+DAY+90)
        b.close()
        self.assertFalse(b.output.exists())
        self.assertTrue(b.handle.cancelled())

    async def test_failed_write_retries_without_partial_caption(self):
        b = self.board
        b.tick("startup", T)
        files = set(self.folder.iterdir())
        previous = b.output.read_bytes()
        with patch("event_schedule.os.replace", side_effect=OSError("busy")):
            b.tick("timer", T+DAY)
        self.assertEqual(files, set(self.folder.iterdir()))
        self.assertEqual(previous, b.output.read_bytes())
        self.assertIn("update failed", self.lines[-1])
        b.tick("timer", T+DAY)
        self.assertIn("South", b.output.read_text(encoding="utf-8"))

    async def test_sdk_poll_does_not_rewrite_or_delay_renewal(self):
        b = self.board
        b.tick("startup", T)
        with patch("event_schedule.os.replace") as replace:
            self.assertTrue(b.tick("client", T+59))
            replace.assert_not_called()
        self.assertEqual(b.renew_at, T+60)
        self.assertTrue(b.tick("timer", T+60))
        self.assertEqual(b.renew_at, T+120)

    async def test_transient_windows_sharing_failure_then_recovery(self):
        b = self.board
        b.tick("startup", T)
        with patch("event_schedule.os.replace", side_effect=PermissionError("file busy")):
            self.assertFalse(b.tick("timer", T+DAY))
        self.assertEqual(b.busy, 1)
        self.assertTrue(b.tick("timer", T+DAY))
        self.assertEqual(b.busy, 0)
        self.assertIn("South", b.output.read_text(encoding="utf-8"))

    def load_server(self):
        # Exercise display and route code without launching any services. drserver imports the whole server
        # (gate, newcomers, social), and those only import cleanly with the real gate first: a fresh copy of
        # it for this test, with nothing listening and its own empty database path.
        import importlib.util
        use_server(self)
        spec = importlib.util.spec_from_file_location("event_test_server",
                                                      Path(__file__).resolve().parents[1] / "drserver.py")
        server = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(server)
        return server

    async def test_display_is_optional_and_restores_the_previous_logger(self):
        server = self.load_server()
        original = self.lines.append
        server.gate.LOGF = original
        server.gate.rpc_index = None
        async with server.event_display(None, self.folder):
            self.assertIsNone(server.EVENTS)
            self.assertIs(server.gate.LOGF, original)

        calendar = self.folder / "calendar.json"
        runtime = self.folder / "display"
        runtime.mkdir()
        with patch("event_schedule.time.time", return_value=T):
            with self.assertRaisesRegex(RuntimeError, "panel stopped"):
                async with server.event_display(calendar, runtime):
                    board = server.EVENTS
                    self.assertTrue(board.output.is_file())
                    server.gate.LOGF("unrelated diagnostic")
                    self.assertEqual(self.lines[-1], "unrelated diagnostic")
                    raise RuntimeError("panel stopped")
        self.assertIsNone(server.EVENTS)
        self.assertIs(server.gate.LOGF, original)
        self.assertTrue(board.handle.cancelled())
        self.assertFalse(board.output.exists())

    async def test_shared_display_survives_either_close_order(self):
        server = self.load_server()
        original = self.lines.append
        server.gate.LOGF = original
        server.gate.rpc_index = None
        calendar = self.folder / "calendar.json"
        for first in (0, 1):
            runtime = self.folder / str(first)
            runtime.mkdir()
            active = []
            with self.subTest(first=first), patch("event_schedule.time.time", return_value=T), \
                    patch("event_schedule.asyncio.get_running_loop") as loop:
                loop.return_value.time.return_value = 0
                try:
                    for _ in range(2):
                        scope = server.event_display(calendar, runtime)
                        await scope.__aenter__()
                        active.append(scope)
                        if len(active) == 1:
                            board = server.EVENTS
                            hook = server.gate.LOGF
                    self.assertIs(server.EVENTS, board)
                    self.assertIs(server.gate.LOGF, hook)
                    self.assertEqual(loop.return_value.call_later.call_count, 1)
                    await active.pop(first).__aexit__(None, None, None)
                    self.assertIs(server.EVENTS, board)
                    self.assertTrue(board.output.exists())
                    self.assertTrue(board.tick("client", T + DAY))
                    self.assertEqual(board.previous["daily"]["mode"], "South")
                finally:
                    while active:
                        await active.pop().__aexit__(None, None, None)
                self.assertIsNone(server.EVENTS)
                self.assertIs(server.gate.LOGF, original)
                self.assertTrue(board.closed)
                self.assertFalse(board.output.exists())

    async def test_conflicting_display_cannot_replace_the_active_one(self):
        server = self.load_server()
        server.gate.LOGF = self.lines.append
        server.gate.rpc_index = None
        runtime = self.folder / "shared"
        runtime.mkdir()
        rival = self.folder / "other.json"
        rival.write_text(json.dumps([dict(DAILY, modes=["Other"])]), encoding="utf-8")
        with patch("event_schedule.time.time", return_value=T), \
                patch("event_schedule.asyncio.get_running_loop") as loop:
            loop.return_value.time.return_value = 0
            async with server.event_display(self.folder / "calendar.json", runtime):
                original = server.EVENTS
                caption = original.output.read_bytes()
                with self.assertRaisesRegex(RuntimeError, "different event display"):
                    async with server.event_display(rival, runtime):
                        self.fail("replaced the active calendar")
                self.assertIs(server.EVENTS, original)
                self.assertEqual(original.output.read_bytes(), caption)
                self.assertEqual(loop.return_value.call_later.call_count, 1)

    async def test_external_events_board_rejected_cleanly(self):
        server = self.load_server()
        server.gate.LOGF = self.lines.append
        server.gate.rpc_index = None
        server.EVENTS = self.board
        with self.assertRaisesRegex(RuntimeError, "different event display"):
            async with server.event_display(self.folder / "calendar.json", self.folder):
                self.fail("replaced an externally installed event board")
        self.assertIs(server.EVENTS, self.board)

    async def test_board_init_failure_closes_schedule_handle(self):
        runtime = self.folder / "initfail"
        runtime.mkdir()
        def boom(_name):
            raise RuntimeError("bad rpc_index")
        with self.assertRaisesRegex(RuntimeError, "bad rpc_index"):
            EventBoard(self.folder / "calendar.json", runtime, self.lines.append, rpc_index=boom)
        (runtime / "event-schedule.sqlite").unlink()

    async def test_display_teardown_preserves_a_newer_logger(self):
        server = self.load_server()
        server.gate.LOGF = self.lines.append
        server.gate.rpc_index = None
        newer = [].append
        runtime = self.folder / "display"
        runtime.mkdir()
        with patch("event_schedule.time.time", return_value=T):
            async with server.event_display(self.folder / "calendar.json", runtime):
                server.gate.LOGF = newer
        self.assertIs(server.gate.LOGF, newer)
        self.assertIsNone(server.EVENTS)

    async def test_forwarded_log_and_stale_callback_after_reopen(self):
        server = self.load_server()
        server.gate.LOGF = self.lines.append
        server.gate.rpc_index = None
        runtime = self.folder / "display"
        runtime.mkdir()
        calendar = self.folder / "calendar.json"
        with patch("event_schedule.time.time", return_value=T):
            async with server.event_display(calendar, runtime):
                old = server.EVENTS
                forward = server.gate.LOGF
                # Another panel can keep forwarding through its previous logger.
                server.gate.LOGF = lambda line: forward(line)
            async with server.event_display(calendar, runtime):
                current = server.EVENTS
                line = "[gate local] -> sample.OnTeleportIn(42, 0)"
                with patch("event_schedule.asyncio.get_running_loop") as loop:
                    server.gate.LOGF(line)
                    self.assertEqual(self.lines.count(line), 1)
                    self.assertEqual(current.progress.map_id, 42)
                    self.assertEqual(old.progress.stage, "preview")
                    loop.return_value.call_soon.assert_called_once_with(current.tick, "map")
                    self.assertFalse(old.tick("timer", T))
                    loop.return_value.call_later.assert_not_called()
                old.close()
                self.assertTrue(current.output.exists())

    async def test_sdk_clock_and_optional_query(self):
        server = self.load_server()

        def request(path, host="drloader.local"):
            return server.route(host, "GET", path, {}, b"")

        with patch.object(server.time, "time", return_value=T+0.5):
            self.assertIsNone(request("/offline-events"))
            baseline = request("/sdk/server_time")
            server.EVENTS = self.board
            self.assertEqual(request("/sdk/server_time"), baseline)
            self.assertEqual(json.loads(baseline[2])["data"]["time"], T)
            self.assertEqual(json.loads(request("/offline-events")[2])[0]["mode"], "North")
            self.assertIsNone(request("/offline-events", "other.local"))
            self.board.output.unlink()
            with patch("event_schedule.os.replace", side_effect=OSError("busy")):
                self.assertEqual(request("/sdk/server_time"), baseline)
                self.assertEqual(request("/offline-events")[0], 503)

    async def test_busy_display_never_waits_for_the_entry_writer(self):
        board = self.board
        self.assertTrue(board.tick("startup", T))
        writer = Schedule(read_calendar(self.folder / "calendar.json"),
                          self.folder / "event-schedule.sqlite")
        self.addCleanup(writer.close)
        self.assertGreater(writer.db.execute("PRAGMA busy_timeout").fetchone()[0], 0)
        self.assertTrue(writer.claim("daily", T, "sample", "first", T))
        writer.db.execute("BEGIN IMMEDIATE")
        try:
            self.assertFalse(board.tick("client", T + DAY))
            self.assertEqual(board.schedule.db.execute("PRAGMA busy_timeout").fetchone()[0], 0)
            self.assertEqual(board.busy, 1)
            self.assertEqual(board.previous["daily"]["mode"], "North")
        finally:
            writer.db.rollback()
        self.assertTrue(board.tick("client", T + DAY))
        self.assertEqual(board.busy, 0)
        self.assertEqual(board.previous["daily"]["mode"], "South")
        self.assertFalse(writer.claim("daily", T + DAY, "sample", "first", T + DAY))
        self.assertTrue(writer.claim("daily", T + DAY, "sample", "second", T + DAY))
        self.assertEqual(writer.db.execute("SELECT count(*) FROM receipts").fetchone()[0], 2)

    async def test_shortened_diagnostics_cannot_select_a_different_map(self):
        server = self.load_server()
        server.gate.LOGF = self.lines.append
        server.gate.rpc_index = None
        runtime = self.folder / "display"
        runtime.mkdir()
        # The current logger slices every argument before joining them. At
        # exactly the limit, the visible digits could be a longer ID's prefix.
        for limit, expected in [(80, 123456), (7, 123456), (6, None), (4, None),
                                (0, None), (-1, None)]:
            with self.subTest(limit=limit), patch("event_schedule.time.time", return_value=T):
                server.gate.LOG_ARG = limit
                async with server.event_display(self.folder / "calendar.json", runtime):
                    progress = server.EVENTS.progress
                    digits = repr(123456)[:limit]
                    server.gate.LOGF(f"[gate local] -> sample.OnTeleportIn({digits}, 0)")
                    server.gate.LOGF("[gate local] <- sample.SetSpaceChangeFinished()")
                    server.gate.LOGF("[gate local] <- sample.Space.OnTeleportDoneSec()")
                    self.assertNotEqual(progress.stage, "in_map")
                    server.gate.LOGF("[gate local] <- sample.Space.OnTeleportDone()")
                    self.assertEqual(progress.map_id, expected)
                    self.assertEqual(progress.stage, "in_map" if expected else "preview")


if __name__ == "__main__":
    unittest.main()
