"""Optional single-player subtitle panel for the local Haven trial. -AA"""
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
        self.last = None
        self.failed = False
        self.publish("")

    def publish(self, text):
        if text == self.last:
            return
        encoded = text.encode("utf-16-le")
        if len(encoded) > SIZE-TEXT-2:
            raise ValueError("Haven subtitle exceeds panel capacity")
        self.version = (self.version+2) & 0xffffffff or 2
        WORD.pack_into(self.buf, 0, self.version-1)
        WORD.pack_into(self.buf, 4, 0)
        self.buf[TEXT:] = encoded.ljust(SIZE-TEXT, b"\0")
        WORD.pack_into(self.buf, 0, self.version)
        self.last = text

    def select(self, session):
        self.session = session
        self.failed = False
        self.last = None
        self.publish("")
        # Acknowledge only after clearing the old caption and queued request.
        WORD.pack_into(self.buf, ATTACHING, 0)

    def view(self):
        s, m = self.session, self.mission
        if not s or s.position is None:
            return "", None
        rec = s.progress()
        step, line = rec.get("step", 0), rec.get("line", 0)
        at_guide = nearby(s, m.points[2], 2)
        # Nearest marker wins when the start and guide radii overlap.
        if at_guide and step != 2 and m.guide_lines:
            actor = m.points[2].name
            kind = 0 if step < 2 else 2 if step == len(m.steps) else 1
            goal = m.title + " complete" if step == len(m.steps) else m.steps[step]
            if m.guide_lines[kind] and (step == len(m.steps) or
                    not nearby(s, m.points[step], step) or
                    math.dist(s.position, m.points[2].xyz) < math.dist(s.position, m.points[step].xyz)):
                return f"{actor}: {m.guide_lines[kind]}\n{goal}", None
        if step == len(m.steps):
            return (f"{m.points[2].name}  |  {m.title} complete" if at_guide else ""), None
        point = m.points[step]
        if not nearby(s, point, step):
            dx, dy, dz = (v-p for v, p in zip(point.xyz, s.position))
            label = f"Haven   ΔX {dx:+.1f}   ΔY {dy:+.1f}   ΔZ {dz:+.1f}"
            return f"{label}  |  {m.steps[step]}", None
        lines = m.conversations[step]
        if line:
            actor, text = lines[line-1]
            action = "Next" if line < len(lines) else "Finish"
            return f"{actor}   {line}/{len(lines)}    [F8] {action}\n{text}", step
        verb = "Talk to " if step == 2 else "Continue at "
        return f"[F8] {verb}{point.name}\n{m.steps[step]}", step

    def tick(self):
        if WORD.unpack_from(self.buf, ATTACHING)[0]:
            self.select(None)
            return
        text, step = self.view()
        if self.failed and step is not None:
            text = "Save failed. Retry with F8.\n" + text
        else:
            self.failed = False
        requested = WORD.unpack_from(self.buf, 4)[0]
        if requested:
            WORD.pack_into(self.buf, 4, 0)
        if requested == self.version and text == self.last and step is not None:
            try:
                saved = self.session.interact(step, read_line=True)
            except OSError:
                self.failed = True
                self.last = None
                self.tick()
                return
            self.failed = False
            if saved:
                self.last = None
                text, _ = self.view()
        self.publish(text)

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
