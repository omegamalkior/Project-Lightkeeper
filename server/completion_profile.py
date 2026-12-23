"""Atomic updates to permanent fields on a unified save profile."""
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
        self.shapes = deepcopy(fields) if type(fields) is dict else {}
        self.fields = frozenset(fields)
        if not self.fields or not all(type(k) is str and k for k in self.fields):
            raise ValueError("Expected nonempty field names")
        self.profile = profile
        self.role = role

    def read(self):
        """Return detached values from the current in-memory profile."""
        avatar = self.profile.data["avatars"][self.role]
        return {key: deepcopy(avatar.get(key, {})) for key in self.fields}

    def apply(self, changes):
        """Commit absolute updates together, preserving all omitted values."""
        if type(changes) is not dict or not self.fields.issuperset(changes):
            raise ValueError("Unexpected completion fields")
        patch = deepcopy(changes)

        def edit(staged):
            avatar = staged["avatars"][self.role]
            changed = False
            for key, partial in patch.items():
                old = avatar.get(key, {})
                updated = advance(old, partial, shape=self.shapes.get(key))
                if updated != old:
                    avatar[key] = updated
                    changed = True
            return changed

        return self.profile.transact(edit)


class SharedCompletion:
    """Permanent progress for one registered role in progress.Profile.

    Pass a trusted mapping of sections to counter/flag templates to allow
    first awards on empty profiles. Names alone only allow existing fields.
    """

    def __init__(self, profile, role, fields):
        if isinstance(fields, str):
            raise TypeError("Expected a collection of section names")
        self.shapes = deepcopy(fields) if type(fields) is dict else {}
        self.fields = frozenset(fields)
        if not self.fields or not all(type(k) is str and k for k in self.fields):
            raise ValueError("Expected nonempty section names")
        self.profile = profile
        self.role = role

    def read(self):
        view = self.profile.read(self.role)
        return {key: view.system(key) for key in self.fields}

    def apply(self, changes, *, receipt=None):
        """Return whether progress advanced, independently of receipt storage.

        Submit one complete, validated event. Even a non-advancing event
        consumes its ID so a conflicting retry cannot award extra progress.
        """
        if type(changes) is not dict or not self.fields.issuperset(changes):
            raise ValueError("Unexpected completion sections")
        if not changes:
            return False
        patch = deepcopy(changes)
        changed = False

        def edit(draft):
            nonlocal changed
            for key, partial in patch.items():
                if type(partial) is dict and not partial:
                    raise ValueError("Empty completion section")
                section = draft.system(key)
                updated = advance(section, partial, shape=self.shapes.get(key))
                if updated != section:
                    section.update(updated)
                    changed = True
            return changed or receipt is not None

        if receipt is None:
            return self.profile.transact(self.role, edit)
        committed = self.profile.apply_once(self.role, "completion", receipt, edit)
        return committed and changed
