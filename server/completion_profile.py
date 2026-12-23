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

    def claim_reward(self, path, *, receipt, amount, rewards, credit):
        """Stage one eligible permanent flag inside a ProfileRewards award.

        Pass the ProfileRewards class and a draft-only credit callback. The
        caller must check eligibility first and reuse one stable event ID.
        Existing partial records are never automatically paid or repaired.
        """
        if type(receipt) is not str or not receipt.strip():
            raise ValueError("Expected a stable reward ID")
        if type(path) is not tuple or len(path) < 2:
            raise ValueError("Expected a section and a permanent claim flag")
        field = self.shapes
        for key in path:
            if type(key) is not str or not key or type(field) is not dict or key not in field:
                raise ValueError("Undeclared claim path")
            field = field[key]
        if type(field) is not bool:
            raise ValueError("Expected a permanent claim flag")

        section = path[0]
        change = True
        for key in reversed(path[1:]):
            change = {key: change}

        def grant(draft, value):
            record = draft.system(section)
            updated = advance(record, change, shape=self.shapes[section])
            if updated == record or not draft.claim("completion", receipt):
                return False
            record.update(updated)
            return credit(draft, value) is True

        # The callback and the outer award share a single immutable event ID.
        return rewards(self.profile, grant).award(self.role, receipt, amount)
