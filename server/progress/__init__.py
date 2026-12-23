"""Local progress transactions for cooperating offline feature handlers.

Each profile has its own directory. No import-time file access or implicit
account selection. Feature code owns the values inside its sections.
"""
import copy
from pathlib import Path
import threading

from . import store
from .store import Conflict, InvalidSave, check


def _id(value):
    if type(value) is int and value > 0:
        return str(value)
    if type(value) is str and value.strip():
        return value
    raise ValueError("Expected a nonempty ID")


def _validate_role(state):
    for section in ("systems", "characters", "receipts"):
        entries = state.get(section)
        check(type(entries) is dict, f"Missing or invalid {section}")
        for name, fields in entries.items():
            check(name.strip() and type(fields) is dict, f"Invalid {section} entry")
            if section == "receipts":
                for receipt, recorded in fields.items():
                    check(receipt.strip() and recorded is True, "Invalid receipt")


class Changes:
    """A private working copy for one role. Only Profile.transact publishes it."""

    def __init__(self, settings, role):
        self.settings = settings
        self._role = role

    def system(self, name):
        """Get the role's section for one cooperating system."""
        return self._role["systems"].setdefault(_id(name), {})

    def character(self, character_id):
        """Get a character's section within this role."""
        return self._role["characters"].setdefault(_id(character_id), {})

    def claimed(self, system, receipt):
        return _id(receipt) in self._role["receipts"].get(_id(system), {})

    def claim(self, system, receipt):
        """Reserve an already validated event in the same edit as its effects."""
        if self.claimed(system, receipt):
            return False
        self._role["receipts"].setdefault(_id(system), {})[_id(receipt)] = True
        return True


class Profile:
    """A snapshot of a single progress directory. Reopen after a Conflict."""

    def __init__(self, directory):
        self._open(Path(directory).resolve() / store.FILENAME, directory_profile=True)

    def _open(self, path, *, directory_profile=False):
        self.path = path
        self._directory_profile = directory_profile
        self._snapshot = store.read(self.path)
        self._data = self._decode(self._snapshot)
        self._lock = threading.RLock()
        self._editing = False

    @staticmethod
    def _decode(raw):
        return store.decode(raw, _validate_role)

    @staticmethod
    def _encode(data, previous):
        return data

    @staticmethod
    def _view(data, role):
        return Changes(data["settings"], data["roles"][_id(role)])

    @property
    def revision(self):
        with self._lock:
            return self._data["revision"]

    def roles(self):
        with self._lock:
            return tuple(self._data["roles"])

    def read(self, role):
        """Return detached settings, role sections and character sections."""
        with self._lock:
            return copy.deepcopy(self._view(self._data, role))

    def register(self, role):
        """Register an existing role ID. Never overwrite an existing role."""
        key = _id(role)

        def add(data):
            if key in data["roles"]:
                raise ValueError("Duplicate role")
            data["roles"][key] = {"systems": {}, "characters": {}, "receipts": {}}
            return True

        return self._write(add)

    def transact(self, role, change):
        """Run one synchronous edit. Return True to publish, False to discard.

        An exception aborts the entire action. Keep external effects (for
        example, announcing a reward) outside the callback and after success.
        """
        def apply(data):
            return change(self._view(data, role))

        return self._write(apply)

    def apply_once(self, role, system, receipt, change):
        """Apply a trusted event exactly once per role and system."""
        def apply(draft):
            return draft.claim(system, receipt) and change(draft)

        return self.transact(role, apply)

    def _publish(self, raw, updated):
        self._snapshot, self._data = raw, updated

    def _write(self, edit, *, pending_save=False):
        with self._lock:
            if self._editing:
                raise RuntimeError("Combine nested edits in one transaction")
            self._editing = True
            try:
                # Never invoke an external callback on a stale profile.
                # A pending in-memory save has no external callback. The
                # final snapshot check in commit covers it, including no-ops.
                if not pending_save and store.read(self.path) != self._snapshot:
                    raise Conflict("Reload the profile before editing newer progress")
                draft = copy.deepcopy(self._data)
                accepted = edit(draft)
                if type(accepted) is not bool:
                    raise TypeError("The transaction must return True or False")
                if not accepted:
                    return False
                raw, updated = store.commit(self.path, self._snapshot, draft, self._decode,
                                            self._encode, self._directory_profile)
                if raw == self._snapshot:
                    if pending_save:
                        # A direct edit may normalize back to the stored JSON
                        # types. Keep the live handles usable by the next edit.
                        self._publish(raw, updated)
                    return False
                self._publish(raw, updated)
                return True
            finally:
                self._editing = False

    @staticmethod
    def recover_to(source, destination):
        """Export the last valid previous generation into a new directory."""
        store.recover_file(Path(source).resolve() / store.FILENAME,
                           Path(destination).resolve() / store.FILENAME, Profile._decode,
                           directory_profile=True)
        return Profile(destination)
