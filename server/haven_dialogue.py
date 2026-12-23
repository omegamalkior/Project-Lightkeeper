"""Optional single-player subtitle panel for the local Haven trial. -AA -A"""
import asyncio
import math
import mmap
import struct

# Same desktop session only. No game text is written to the shared save.
# Three aligned 32-bit words (version, requested version, attaching), then UTF-16LE.
SIZE = 8192
WORD = struct.Struct("<I")
ATTACHING = 8
TEXT = 12
_NO_ROSTER = object()

# The standalone trial does not install the shared save module. Only its
# typed rejections require a fresh profile. Unexpected errors still surface.
try:
    from progress.store import Conflict, InvalidSave
except ModuleNotFoundError as missing:
    if missing.name not in ("progress", "progress.store"):
        raise
    _REOPEN_ERRORS = ()
else:
    _REOPEN_ERRORS = (Conflict, InvalidSave)


class _BadCaption(ValueError):
    pass


def _required(value):
    if not isinstance(value, str) or not value.strip():
        raise _BadCaption("Missing subtitle field")
    return value


def _encode(text):
    if not isinstance(text, str) or "\0" in text or len(text) > (SIZE-TEXT-2)//2:
        raise _BadCaption("Invalid subtitle")
    try:
        encoded = text.encode("utf-16-le")
    except UnicodeEncodeError as error:
        raise _BadCaption("Invalid subtitle character") from error
    if len(encoded) > SIZE-TEXT-2:
        raise _BadCaption("Haven subtitle exceeds panel capacity")
    return encoded


def _turn(lines, line):
    pair = lines[line-1]
    if not isinstance(pair, (tuple, list)) or len(pair) != 2:
        raise _BadCaption("Missing subtitle pair")
    actor, text = pair
    action = "Next" if line < len(lines) else "Finish"
    return f"{_required(actor)}   {line}/{len(lines)}    [F8] {action}\n{_required(text)}"


def nearby(session, marker, step):
    # Same conservative overlap allowance as the existing walking trial.
    radius = min(marker.radius, 1.65) if step in (1, 2) else marker.radius
    return session.position is not None and math.dist(session.position, marker.xyz) <= radius


class Panel:
    def __init__(self, mission, buf):
        self.mission = mission
        self.buf = buf
        self.version = WORD.unpack_from(buf)[0] & ~1
        self.session = None
        self._role = _NO_ROSTER
        self.last = None
        self.published_step = None
        self.failed = False
        self.waiting_for_reopen = False
        self.publish("")

    def _current(self):
        return self.buf[TEXT:] == self.payload and WORD.unpack_from(self.buf)[0] == self.version

    def publish(self, text, step=None):
        # Two objectives at the same marker can have identical captions.
        if text == self.last and step == self.published_step and self._current():
            return
        self.payload = _encode(text).ljust(SIZE-TEXT, b"\0")
        self.version = (self.version+2) & 0xffffffff or 2
        if self.version == WORD.unpack_from(self.buf)[0]:
            self.version = (self.version+2) & 0xffffffff or 2
        WORD.pack_into(self.buf, 0, self.version-1)
        WORD.pack_into(self.buf, 4, 0)
        self.buf[TEXT:] = self.payload
        WORD.pack_into(self.buf, 0, self.version)
        self.last = text
        self.published_step = step

    def select(self, session):
        self.session = session
        self._role = getattr(session, "role", _NO_ROSTER)
        self.failed = False
        self.waiting_for_reopen = False
        self.last = None
        self.publish("")
        # Acknowledge only after clearing the old caption and queued request.
        WORD.pack_into(self.buf, ATTACHING, 0)

    def _changed(self, version):
        if version != self.version:
            return True
        if WORD.unpack_from(self.buf, ATTACHING)[0]:
            self.select(None)
            return True
        # One trial object can change characters without being replaced.
        if getattr(self.session, "role", _NO_ROSTER) != self._role:
            self.select(self.session)
            return True
        return False

    def view(self):
        s, m = self.session, self.mission
        if not s or self._role is None or s.position is None:
            return "", None
        try:
            rec = s.progress()
        except _REOPEN_ERRORS:
            raise
        except ValueError as error:
            # The trial reader rejects inconsistent checkpoints before returning.
            raise _BadCaption("Rejected dialogue state") from error
        if not isinstance(rec, dict):
            raise _BadCaption("Missing dialogue state")
        step, line = rec.get("step", 0), rec.get("line", 0)
        if (type(step) is not int or not 0 <= step <= len(m.steps) or
                type(line) is not int or line < 0 or (step == len(m.steps) and line)):
            raise _BadCaption("Stale subtitle cursor")
        at_guide = nearby(s, m.points[2], 2)
        # Nearest marker wins when the start and guide radii overlap.
        guide = getattr(m, "guide_lines", None)
        if at_guide and step != 2 and isinstance(guide, (tuple, list)) and guide:
            actor = getattr(m.points[2], "name", None)
            kind = 0 if step < 2 else 2 if step == len(m.steps) else 1
            if len(guide) > kind and guide[kind] and (step == len(m.steps) or
                    not nearby(s, m.points[step], step) or
                    math.dist(s.position, m.points[2].xyz) < math.dist(s.position, m.points[step].xyz)):
                goal = (_required(getattr(m, "title", None)) + " complete"
                        if step == len(m.steps) else _required(m.steps[step]))
                return f"{_required(actor)}: {_required(guide[kind])}\n{goal}", None
        if step == len(m.steps):
            if not at_guide:
                return "", None
            name = _required(getattr(m.points[2], "name", None))
            return f"{name}  |  {_required(getattr(m, 'title', None))} complete", None
        point = m.points[step]
        in_range = at_guide if step == 2 else nearby(s, point, step)
        if not in_range:
            dx, dy, dz = (v-p for v, p in zip(point.xyz, s.position))
            label = f"Haven   ΔX {dx:+.1f}   ΔY {dy:+.1f}   ΔZ {dz:+.1f}"
            return f"{label}  |  {_required(m.steps[step])}", None
        if not isinstance(getattr(m, "conversations", None), (tuple, list)) or step >= len(m.conversations):
            raise _BadCaption("Missing conversation")
        lines = m.conversations[step]
        if not isinstance(lines, (tuple, list)) or line > len(lines) or (step == 2 and not lines):
            raise _BadCaption("Missing subtitle line")
        self.following = (lines, line+1) if line < len(lines) else None
        if line:
            return _turn(lines, line), step
        verb = "Talk to " if step == 2 else "Continue at "
        return f"[F8] {verb}{_required(getattr(point, 'name', None))}\n{_required(m.steps[step])}", step

    def tick(self):
        # A newly chosen role can publish now, after select cleared the old request.
        if self._changed(self.version) and self.session is None:
            return
        if self.waiting_for_reopen:
            WORD.pack_into(self.buf, 4, 0)
            return
        version = self.version
        try:
            self._advance(version)
        except _BadCaption:
            if self._changed(version):
                return
            self.failed = False
            WORD.pack_into(self.buf, 4, 0)
            self.publish("")
        except _REOPEN_ERRORS:
            if self._changed(version):
                return
            # A retry with the same character snapshot could replay an old
            # choice. Keep polling for reattachment, without retrying this turn.
            self.session = None
            self._role = _NO_ROSTER
            self.failed = False
            self.waiting_for_reopen = True
            self.publish("Progress unavailable. Reopen the trial to reload your character.")

    def _advance(self, version):
        text, step = self.view()
        # A selection during the read publishes a blank page for the new
        # character. Never restore the former character's text over it.
        if self._changed(version):
            return
        if self.failed and step is not None:
            text = "Save failed. Retry with F8.\n" + text
        else:
            self.failed = False
        requested = WORD.unpack_from(self.buf, 4)[0]
        if requested:
            WORD.pack_into(self.buf, 4, 0)
            # A matching request alone cannot confirm what the reader saw.
            if not self._current():
                self.last = None
                self.publish(text, step)
                return
        if (requested == version and text == self.last and step is not None
                and step == self.published_step):
            if self.following:
                _encode(_turn(*self.following))  # Validate before persisting the next line.
            if self._changed(version):
                return
            try:
                saved = self.session.interact(step, read_line=True)
            except OSError:
                if self._changed(version):
                    return
                self.failed = True
                self.last = None
                self.tick()
                return
            if self._changed(version):
                return
            self.failed = False
            if saved:
                self.last = None
                text, step = self.view()
                if self._changed(version):
                    return
        self.publish(text, step)

    async def run(self):
        try:
            while True:
                self.tick()
                await asyncio.sleep(.1)
        finally:
            self.publish("")
            self.buf.close()


def open_panel(mission, port):
    return Panel(mission, mmap.mmap(-1, SIZE, tagname=fr"Local\LightkeeperHavenV2_{port}"))
