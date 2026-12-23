"""Offline calendar for drserver. No network, game files or wall-clock changes."""
import asyncio
import datetime as dt
import json
import math
import os
import re
import sqlite3
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from event_world import MapProgress


EPOCH = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)
# Leave headroom for the longest allowed period when formatting a future boundary.
LAST_TIME = int((dt.datetime(9999, 1, 1, tzinfo=dt.timezone.utc) - EPOCH).total_seconds()) - 2**31


def instant(value):
    """All boundaries are whole seconds, including a UTC offset in the source."""
    if not isinstance(value, str) or not re.fullmatch(
            r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:Z|[+-]\d\d:[0-5]\d)", value):
        raise ValueError(f"expected ISO timestamp with explicit zone: {value!r}")
    when = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not 0 <= (when - EPOCH).total_seconds() <= LAST_TIME:
        raise ValueError("timestamp outside the supported calendar")
    return int((when - EPOCH).total_seconds())


def utc(stamp):
    return (EPOCH + dt.timedelta(seconds=stamp)).strftime("%Y-%m-%d %H:%M:%SZ")


@dataclass(frozen=True)
class Event:
    id: str
    start: int
    end: int | None
    period: int
    duration: int
    modes: tuple
    limit: int
    maps: tuple = ()

    @classmethod
    def parse(cls, data):
        required = {"id", "start", "modes"}
        optional = {"end", "period", "duration", "limit", "maps"}
        if not isinstance(data, dict) or not required <= data.keys() <= required | optional:
            raise ValueError("expected id, start, modes and only known calendar fields")
        name = data["id"]
        if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", name):
            raise ValueError("invalid event id")
        start = instant(data["start"])
        end = instant(data["end"]) if "end" in data else None
        if end is not None and end <= start:
            raise ValueError(f"{name}: end must be later than start")
        for key in ("period", "duration", "limit"):
            if key in data and (type(data[key]) is not int or not 1 <= data[key] <= 2**31 - 1):
                raise ValueError(f"{name}: expected a positive integer for {key}")
        modes = data["modes"]
        if not isinstance(modes, list) or not modes or not all(
                isinstance(s, str) and s.isprintable() and s.strip() and len(s) <= 80 for s in modes):
            raise ValueError(f"{name}: modes must be short nonempty labels")
        maps = data.get("maps", [])
        if "maps" in data and (not isinstance(maps, list) or not maps or not all(
                type(m) is int and 0 < m <= 2**31 - 1 for m in maps) or len(set(maps)) != len(maps)):
            raise ValueError(f"{name}: maps must be distinct positive space numbers")
        period = data.get("period", 0)
        if not period and (end is None or len(modes) != 1 or "duration" in data):
            raise ValueError(f"{name}: one-shot needs one mode, a fixed end and no duration")
        duration = data.get("duration", period)
        if duration > period:
            raise ValueError(f"{name}: duration exceeds period")
        return cls(name, start, end, period, duration, tuple(modes), data.get("limit", 0), tuple(maps))

    def at(self, now):
        # Half-open windows. Jump straight to the current slot after a long absence.
        if now < self.start:
            return dict(id=self.id, phase="upcoming", next=self.start)
        if self.end is not None and now >= self.end:
            return dict(id=self.id, phase="expired", next=None)
        slot = (now - self.start) // self.period if self.period else 0
        opened = self.start + slot * self.period
        close = opened + self.duration if self.period else self.end
        if self.end is not None:
            close = min(close, self.end)
        if now >= close:
            coming = opened + self.period
            return dict(id=self.id, phase="between", next=min(coming, self.end or coming))
        return dict(id=self.id, phase="active", next=close, opened=opened,
                    mode=self.modes[slot % len(self.modes)], limit=self.limit)


def read_calendar(path):
    rows = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(rows, list) or not rows:
        raise ValueError("expected a nonempty array of events")
    events = [Event.parse(row) for row in rows]
    if len({e.id for e in events}) != len(events):
        raise ValueError("each event needs a distinct id")
    return events


class Schedule:
    """Single calendar per local profile. Receipts live outside character saves."""

    def __init__(self, events, path):
        self.events = {e.id: e for e in events}
        self.db = sqlite3.connect(path, timeout=1)
        try:
            self.db.executescript("""
                CREATE TABLE IF NOT EXISTS clock (id INTEGER PRIMARY KEY, last INTEGER NOT NULL);
                INSERT OR IGNORE INTO clock VALUES (1, 0);
                CREATE TABLE IF NOT EXISTS receipts (
                    event TEXT, opened INTEGER, owner TEXT, request TEXT,
                    PRIMARY KEY(event, owner, request)
                );
                CREATE INDEX IF NOT EXISTS per_window ON receipts(event, owner, opened);
            """)
        except BaseException:
            self.db.close()
            raise

    def close(self):
        self.db.close()

    def _advance(self, now):
        if type(now) is not int or not 0 <= now <= LAST_TIME:
            raise ValueError("expected whole Unix seconds in range")
        # Acquiring the writer lock before checking receipts also serializes two local callers.
        self.db.execute("UPDATE clock SET last=max(last, ?) WHERE id=1", (now,))
        return self.db.execute("SELECT last FROM clock WHERE id=1").fetchone()[0]

    def snapshot(self, now):
        if type(now) is not int or not 0 <= now <= LAST_TIME:
            raise ValueError("expected whole Unix seconds in range")
        current = self.db.execute("SELECT last FROM clock WHERE id=1").fetchone()[0]
        if now > current:
            with self.db:
                current = self._advance(now)
        return [event.at(current) for event in self.events.values()]

    def claim(self, event_id, opened, owner, request, now, *, map_id=None):
        """Record one eligible offline entry, never an inventory or currency grant.

        Called by trusted local code after eligibility checks. A request key must be
        unique per action and stable across retries, even across period boundaries.
        """
        if not all(isinstance(s, str) and s.strip() and len(s) <= 128 for s in (owner, request)):
            raise ValueError("provide an owner and a stable request id")
        if type(opened) is not int:
            raise ValueError("provide the opening timestamp from an active window")
        event = self.events[event_id]
        # Only the activity can supply the actual map. Never authorize via the display.
        if event.maps and (type(map_id) is not int or map_id not in event.maps):
            return False
        with self.db:
            current = self._advance(now)
            state = event.at(current)
            if now < current or state.get("opened") != opened or not event.limit or state["phase"] != "active":
                return False
            used, = self.db.execute(
                "SELECT count(*) FROM receipts WHERE event=? AND owner=? AND opened=?",
                (event_id, owner, opened)).fetchone()
            if used >= event.limit:
                return False
            return self.db.execute("INSERT OR IGNORE INTO receipts VALUES (?,?,?,?)",
                                   (event_id, opened, owner, request)).rowcount == 1


class EventBoard:
    """Publish changes on the existing server loop. No extra listener or worker."""

    def __init__(self, calendar, directory, log, rpc_index=None, *, log_arg=80):
        self.schedule = Schedule(read_calendar(calendar), directory / "event-schedule.sqlite")
        try:
            # Only this display connection shares the server loop. Never wait
            # here for a receipt writer. Independent Schedule writers keep their
            # normal timeout and transaction semantics.
            self.schedule.db.execute("PRAGMA busy_timeout=0")
            self.output = directory / "offline-events.txt"
            self.log = log
            self.previous = {}
            self.progress = MapProgress(rpc_index, log_arg=log_arg)
        except BaseException:
            self.schedule.close()
            raise
        self.handle = None
        self.published = None
        self.renew_at = 0
        self.busy = 0
        self.closed = False

    def gate_log(self, line):
        # Forward existing diagnostics unchanged. Coalesce transitions and keep
        # disk writes outside the game message callback.
        self.log(line)
        if not self.closed and self.progress.observe(line):
            if self.handle:
                self.handle.cancel()
            self.handle = asyncio.get_running_loop().call_soon(self.tick, "map")

    def refresh(self, now, source):
        self.progress.expire()
        stage, map_id = self.progress.stage, self.progress.map_id
        states = self.schedule.snapshot(now)
        for s in states:
            maps = self.schedule.events[s["id"]].maps
            s["map_stage"] = stage
            s["map_id"] = map_id
            s["on_map"] = stage == "in_map" and (not maps or map_id in maps)
        visible = [s for s in states if stage != "in_map" or s["on_map"]]
        active = [s["mode"] for s in visible if s["phase"] == "active"]
        boundary = min((s["next"] for s in visible if s["next"] is not None), default=None)
        # Keep transitions for other maps current in the read-only calendar too.
        wake = min((s["next"] for s in states if s["next"] is not None), default=None)
        for s in states:
            if self.previous.get(s["id"]) != s:
                self.log(f"events: {s['id']} {s['phase']} {s.get('mode', '')} "
                         f"next={utc(s['next']) if s['next'] is not None else '-'} "
                         f"map_stage={stage} map={map_id or '-'} on_map={s['on_map']}")
        self.previous = {s["id"]: s for s in states}
        if source == "client":
            self.log(f"events: client clock checked, active={len(active)}")
        suffix = "  /  next " + utc(boundary) if boundary is not None else ""
        label = " | ".join(active) or "No events active"
        if stage == "in_map":
            label = f"Map {map_id} / {label}"
        elif stage != "preview":
            label = f"Loading map {map_id} / Preview: {label}"
        elif active:
            label = "Preview: " + label
        if len(label) > 180:
            label = label[:177] + "..."
        # An SDK poll often follows a timer tick. Avoid replacing a file being read
        # by the Windows game window when this exact caption is already fresh.
        caption = label + suffix
        if (self.published == caption and self.renew_at - 60 <= now < self.renew_at
                and self.output.is_file()):
            return wake
        # Never display the old state beyond its boundary, even after an unexpected exit.
        until = min(now + 90, boundary) if boundary is not None else now + 90
        remaining = self.progress.remaining()
        if remaining is not None:
            until = min(until, now + math.ceil(remaining))
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.output.parent,
                                             newline="\n", delete=False) as f:
                tmp = Path(f.name)
                f.write(f"{until}\n{caption}\n")
            os.replace(tmp, self.output)
            self.published = caption
            self.renew_at = min(now + 60, until)
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
        return wake

    def tick(self, source="timer", now=None):
        if self.closed:
            return False
        if self.handle:
            self.handle.cancel()
        if now is None:
            now = time.time()
        loop = asyncio.get_running_loop()
        started = loop.time()
        try:
            boundary = self.refresh(int(now), source)
            due = min(self.renew_at, boundary) if boundary is not None else self.renew_at
            delay = max(0.05, due - now - (loop.time() - started))
            self.busy = 0
            fresh = True
        except (OSError, sqlite3.Error, ValueError) as exc:
            # Both caption replacement and a concurrent receipt can be transient.
            # Mask SQLite's extended code to its primary error class.
            code = getattr(exc, "sqlite_errorcode", 0) & 0xff
            transient = isinstance(exc, PermissionError) or (
                code and code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED))
            if transient and self.busy < 3:
                self.busy += 1
                delay = 0.1 * self.busy
            else:
                self.log(f"events: update failed: {exc}")
                delay = 5
            fresh = False
        self.handle = loop.call_later(delay, self.tick)
        return fresh

    def close(self):
        # A newer panel may still forward messages to this logger. Keep the
        # forwarding path intact without rearming a closed display.
        if self.closed:
            return
        self.closed = True
        if self.handle:
            self.handle.cancel()
        try:
            self.schedule.close()
        finally:
            try:
                self.output.unlink(missing_ok=True)
            except OSError as exc:
                self.log(f"events: caption will expire automatically: {exc}")
