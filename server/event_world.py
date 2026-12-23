"""Read-only map progress for the offline event display.

Use the public lifecycle messages already emitted by the local emulator. A
directory response, a clock poll and a teleport request are not map completion.
Never use this diagnostic view to authorize a grant.
"""
import re
import time


# Only read the envelope, the method name and a numeric destination. Do not
# collect method arguments, position data or full messages.
_METHOD = re.compile(
    r"^\[gate ([^\]\r\n]{1,80})\] (->|<-) ([A-Za-z0-9_+/=-]{1,64})\."
    r"([A-Za-z0-9_#.]{1,64})\(")
_DESTINATION = re.compile(r"([1-9][0-9]{0,9})(?:,|\))")
_MOVEMENT = re.compile(r"^\[gate ([^\]\r\n]{1,80})\] <- game update_pos_info \(")


class MapProgress:
    """One local game window per runtime. All correlation state is transient."""

    TIMEOUT = 90

    def __init__(self, rpc_index=None, *, log_arg=80):
        self.log_arg = log_arg
        self.names = {}
        if rpc_index is not None:
            for name in ("SetSpaceChangeFinished", "Space.OnTeleportDone", "OnTeleportOut"):
                self.names[f"#{rpc_index(name)}"] = name
        self.clear()

    def clear(self):
        self.origin = None
        self.map_id = None
        self.stage = "preview"
        self.expires = None

    def remaining(self):
        if self.expires is None:
            return None
        return max(0, self.expires - time.monotonic())

    def expire(self):
        if self.remaining() == 0:
            self.clear()
            return True
        return False

    def observe(self, line):
        """Return true only when a visible state transition needs publishing."""
        changed = self.expire()
        if not line.startswith("[gate "):
            return changed
        if self.stage == "in_map":
            move = _MOVEMENT.match(line, 0, 144)
            if move:
                if move[1] == self.origin[0]:
                    self.expires = time.monotonic() + self.TIMEOUT
                return changed
        msg = _METHOD.match(line, 0, 240)
        if msg is None:
            return changed

        peer, direction, actor, name = msg.groups()
        name = self.names.get(name, name)
        if direction == "->" and name == "OnTeleportIn":
            # A new transfer invalidates the old destination immediately.
            self.clear()
            target = _DESTINATION.match(line, msg.end(), msg.end() + 11)
            # The logger slices repr() before it adds a comma. A digit string
            # filling the slice may be a prefix. Negative slices trim the end.
            if target and len(target[1]) < self.log_arg and int(target[1]) <= 2**31 - 1:
                self.origin = (peer, actor)
                self.map_id = int(target[1])
                self.stage = "travelling"
                self.expires = time.monotonic() + self.TIMEOUT
            return True
        if self.origin != (peer, actor):
            return changed
        if direction == "->" and name == "OnTeleportOut":
            self.clear()
            return True
        if direction == "<-":
            if name == "SetSpaceChangeFinished" and self.stage == "travelling":
                self.stage = "finishing"
                self.expires = time.monotonic() + self.TIMEOUT
                return True
            if name == "Space.OnTeleportDone" and self.stage == "finishing":
                self.stage = "in_map"
                self.expires = time.monotonic() + self.TIMEOUT
                return True
        return changed
