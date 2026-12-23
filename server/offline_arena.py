"""In-process adapter for synthetic participants only. No transport or listeners.

The host supplies the match clock. Trial names are local test
conventions. The normal game server never installs these methods.
"""

import mpack

_GATE_DISPATCH = None


def _dispatcher():
    global _GATE_DISPATCH
    if _GATE_DISPATCH is None:
        from gate import GateSession, pb_field
        _GATE_DISPATCH = (GateSession.on_game_entity_method, pb_field)
    return _GATE_DISPATCH


class OfflineSeat:
    """One host-assigned participant with a single decoded response per request."""

    def __init__(self, arena, name):
        self.arena = arena
        self.name = name
        self._eid = name.encode()
        self._joined = False
        self._reply = None
        self._combat = None

    def bind_combat(self, combat):
        if combat.match is not self.arena or not self._joined or self._combat is not None:
            raise ValueError("expected this seat's active combat host")
        self._combat = combat

    def log(self, message):
        pass

    def request(self, verb, *, participant=None):
        """Route an in-process action through Lightkeeper's application dispatcher."""
        dispatch, pb_field = _dispatcher()
        eid = self._eid if participant is None else participant.encode()
        method = pb_field(1, ("Trial." + verb).encode())
        fields = {1: [eid], 3: [method]}
        self._reply = None
        dispatch(self, fields)
        return None if self._reply is None else mpack.unpack(self._reply)

    def cs_Trial__Join(self, eid):
        if not self._joined and eid == self._eid and self.arena.join(self.name):
            self._joined = True
            self._reply = mpack.pack({"team": self.arena.players[self.name].team})

    def cs_Trial__Read(self, eid):
        if self._joined and eid == self._eid:
            self._reply = mpack.pack(self.arena.snapshot())

    def cs_Trial__Results(self, eid):
        if self._joined and eid == self._eid and self._combat is not None:
            final = self._combat.result()
            if final is not None:
                self._reply = mpack.pack(final)

    def cs_Trial__Leave(self, eid):
        if self._joined and eid == self._eid and self.arena.leave(self.name):
            self._joined = False
            self._combat = None
            self._reply = mpack.pack({"left": True})
