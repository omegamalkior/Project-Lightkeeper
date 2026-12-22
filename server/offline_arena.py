"""In-process adapter for synthetic participants only. No transport or listeners.

The host supplies the match clock. Trial names are local test
conventions. The normal game server never installs these methods.
"""

import mpack


class OfflineSeat:
    """One host-assigned participant with a single decoded response per request."""

    def __init__(self, arena, name):
        self.arena = arena
        self.name = name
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
        from gate import GateSession, pb_field

        if participant is None:
            participant = self.name
        method = pb_field(1, ("Trial." + verb).encode())
        fields = {1: [participant.encode()], 3: [method]}
        self._reply = None
        GateSession.on_game_entity_method(self, fields)
        return None if self._reply is None else mpack.unpack(self._reply)

    def cs_Trial__Join(self, eid):
        if not self._joined and eid == self.name.encode() and self.arena.join(self.name):
            self._joined = True
            self._reply = mpack.pack({"team": self.arena.players[self.name].team})

    def cs_Trial__Read(self, eid):
        if self._joined and eid == self.name.encode():
            self._reply = mpack.pack(self.arena.snapshot())

    def cs_Trial__Results(self, eid):
        if self._joined and eid == self.name.encode() and self._combat is not None:
            final = self._combat.result()
            if final is not None:
                self._reply = mpack.pack(final)

    def cs_Trial__Leave(self, eid):
        if self._joined and eid == self.name.encode() and self.arena.leave(self.name):
            self._joined = False
            self._combat = None
            self._reply = mpack.pack({"left": True})
