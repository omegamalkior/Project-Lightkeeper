"""Check ordered map observations in offline tests. No client or save access."""

_OMITTED = object()
_MAX_DESTINATION = 0x7fffffff
_MAX_COORD = 3.4028234663852886e38


def _valid_position(point):
    if not isinstance(point, (tuple, list)) or len(point) != 3:
        return False
    for n in point:
        if (type(n) is not int and type(n) is not float) or not -_MAX_COORD <= n <= _MAX_COORD:
            return False
    return True


class TransitionCheck:
    """Check a sequence of destinations without treating requests as arrivals.

    Give each entry its own handle. Supply that handle and the observed space
    to line(). A successful line returns True exactly once. The confirmed
    pair is an immutable observation. The caller owns persistence.

    event_only=True allows untagged dry events until a position is supplied.
    After discarding a handle, retries require both the handle and space.
    A route succeeds when index reaches len(steps). An unexpected entry
    ends observation early, so finished alone is insufficient.
    """

    __slots__ = ("steps", "index", "waiting", "finished", "confirmed", "participant",
                 "_attempt", "_point", "_changed", "_require_position", "_require_match")

    def __init__(self, steps, *, event_only=False):
        if type(event_only) is not bool:
            raise ValueError("Expected a boolean event_only flag")
        self.steps = tuple(steps)
        if not self.steps:
            raise ValueError("Expected at least one destination")
        for n in self.steps:
            if type(n) is not int or not 0 < n <= _MAX_DESTINATION:
                raise ValueError("Expected positive integer destinations")
        self.index = 0
        self.waiting = False
        self.finished = False
        self.confirmed = None
        self.participant = None
        self._attempt = None
        self._point = None
        self._changed = False
        self._require_position = not event_only
        self._require_match = not event_only

    def _discard(self):
        # Also retire a queued follow-up when there is no active entry.
        if self._attempt is not None:
            self._require_match = True
        self._attempt = self._point = None
        self.waiting = self._changed = False

    def entry(self, participant, requested, accepted, *, position=_OMITTED):
        """Stage the target and return the handle to use for this attempt."""
        if self.finished or participant is None or type(accepted) is not bool:
            return None
        if type(requested) is not int or not 0 < requested <= _MAX_DESTINATION:
            return None
        if self.participant is not None and participant is not self.participant:
            return None
        expected = self.steps[self.index]
        if not accepted:
            if requested == expected:
                self._discard()
            return None
        if self.participant is None and requested != expected:
            return None
        if self.waiting or requested != expected:
            self._discard()
            self.finished = True
            return None
        # A route with positions must never downgrade to event-only evidence.
        if self._require_position or position is not _OMITTED:
            self._require_position = self._require_match = True
            if not _valid_position(position):
                self._discard()
                return None
            self._point = tuple(position)
        self.participant = participant
        self._attempt = object()
        self.waiting = True
        self._changed = False
        return self._attempt

    def cancel(self, attempt):
        if not self.waiting or attempt is not self._attempt:
            return False
        self._discard()
        return True

    def line(self, message, *, attempt=None, space=None):
        """Consume one isolated event name. Do not pass whole diagnostic lines."""
        if self.finished or not self.waiting or not isinstance(message, str):
            return False
        expected = self.steps[self.index]
        if self._require_match or attempt is not None:
            if attempt is not self._attempt:
                return False
        if self._require_match or space is not None:
            if type(space) is not int or space != expected:
                return False
        event = message.strip()
        if event in ("SetSpaceChangeFinished", "Space.SetSpaceChangeFinished"):
            self._changed = True
            return False
        if not self._changed or event not in ("Space.OnTeleportDone", "OnTeleportDone"):
            return False
        if self._point is not None:
            self.confirmed = (expected, self._point)
        self._point = None
        self.waiting = self._changed = False
        self.index += 1
        self.finished = self.index == len(self.steps)
        return True

    def take_next(self, completed):
        """Consume a pending step once, for an event-only dry fixture."""
        if (self.finished or self.waiting or self._require_match or completed is None
                or completed is not self._attempt):
            return None
        self._attempt = None
        return self.steps[self.index]
