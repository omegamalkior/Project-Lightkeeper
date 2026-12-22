"""Atomic updates to existing completion fields on a unified save profile."""
from copy import deepcopy

from completion_update import advance


class CompletionProfile:
    """Bind trusted permanent fields to one role on an existing Profile.

    The caller owns the profile and defines its existing field names. No second
    writer, schema migration or character creation is performed here.
    """

    def __init__(self, profile, role, fields):
        if not callable(getattr(profile, "transact", None)):
            raise TypeError("Expected a transactional profile")
        if isinstance(fields, str):
            raise TypeError("Expected a collection of field names")
        self.fields = frozenset(fields)
        if not self.fields or not all(type(k) is str and k for k in self.fields):
            raise ValueError("Expected nonempty field names")
        self.profile = profile
        self.role = role

    def read(self):
        """Return detached values from the current in-memory profile."""
        avatar = self.profile.data["avatars"][self.role]
        return {key: deepcopy(avatar[key]) for key in self.fields}

    def apply(self, changes):
        """Commit absolute updates together, preserving all omitted values."""
        if type(changes) is not dict or not self.fields.issuperset(changes):
            raise ValueError("Unexpected completion fields")
        patch = deepcopy(changes)

        def edit(staged):
            avatar = staged["avatars"][self.role]
            changed = False
            for key, partial in patch.items():
                old = avatar[key]
                updated = advance(old, partial)
                if updated != old:
                    avatar[key] = updated
                    changed = True
            return changed

        return self.profile.transact(edit)


class SharedCompletion:
    """Permanent progress for one registered role in progress.Profile."""

    def __init__(self, profile, role, fields):
        if isinstance(fields, str):
            raise TypeError("Expected a collection of section names")
        self.fields = frozenset(fields)
        if not self.fields or not all(type(k) is str and k for k in self.fields):
            raise ValueError("Expected nonempty section names")
        self.profile = profile
        self.role = role

    def read(self):
        view = self.profile.read(self.role)
        return {key: view.system(key) for key in self.fields}

    def apply(self, changes, *, receipt=None):
        """Commit existing fields together. Supply a stable ID for retry safety."""
        if type(changes) is not dict or not self.fields.issuperset(changes):
            raise ValueError("Unexpected completion sections")
        patch = deepcopy(changes)

        def edit(draft):
            changed = False
            for key, partial in patch.items():
                section = draft.system(key)
                updated = advance(section, partial)
                if updated != section:
                    section.update(updated)
                    changed = True
            return changed

        if receipt is None:
            return self.profile.transact(self.role, edit)
        return self.profile.apply_once(self.role, "completion", receipt, edit)
