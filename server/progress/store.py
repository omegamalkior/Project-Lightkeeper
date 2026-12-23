"""Crash-safe local storage for the optional progress file, independent of the gate."""
from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
import tempfile


FILENAME = "lightkeeper-progress.json"
FORMAT = "lightkeeper-progress"
VERSION = 1


class InvalidSave(ValueError):
    """The file cannot be used safely by this build."""


class Conflict(RuntimeError):
    """Reopen the profile and revalidate the action before retrying."""


class StaleWrite(Conflict):
    """A changed draft lost its final comparison under the writer lock."""


def check(condition, message):
    if not condition:
        raise InvalidSave(message)


def _object(pairs):
    result = dict(pairs)
    check(len(pairs) == len(result), "Duplicate key in progress file")
    return result


def _json_value(value):
    # Tuples and non-string keys would silently change on the next load.
    if type(value) is dict:
        for key, item in value.items():
            check(type(key) is str, "Save keys must be strings")
            _json_value(item)
    elif type(value) is list:
        for item in value:
            _json_value(item)
    elif type(value) is float:
        check(math.isfinite(value), "Non-finite number")
    else:
        check(value is None or type(value) in (str, int, bool), "Expected JSON-compatible data")


def _finite_float(text):
    value = float(text)
    check(math.isfinite(value), "Non-finite number")
    return value


def _reject_constant(token):
    raise InvalidSave(f"Non-finite number: {token}")


def same_json(left, right):
    """Exact-type JSON equality without serializing both trees to strings."""
    if type(left) is not type(right):
        return False
    if type(left) is dict:
        return len(left) == len(right) and all(k in right and same_json(v, right[k]) for k, v in left.items())
    if type(left) is list:
        return len(left) == len(right) and all(same_json(a, b) for a, b in zip(left, right))
    if type(left) is float:
        return left == right and math.copysign(1.0, left) == math.copysign(1.0, right)
    return left == right


def validate(data, validate_role, *, _json_checked=False):
    if not _json_checked:
        try:
            _json_value(data)
        except RecursionError as error:
            raise InvalidSave("Cyclic or excessively deep progress data") from error
    check(type(data) is dict and data.get("format") == FORMAT, "Unrecognized progress file")
    check(type(data.get("version")) is int and data["version"] == VERSION,
          "Unsupported progress version. Use a compatible build.")
    check(type(data.get("revision")) is int and data["revision"] >= 0, "Invalid revision")
    check(type(data.get("settings")) is dict, "Invalid profile settings")
    check(type(data.get("roles")) is dict, "Missing role data")
    for role, state in data["roles"].items():
        check(role.strip() and type(state) is dict, "Invalid role")
        validate_role(state)


def parse(raw):
    try:
        return json.loads(raw, object_pairs_hook=_object,
                          parse_float=_finite_float, parse_constant=_reject_constant)
    except InvalidSave:
        raise
    except (ValueError, RecursionError) as error:
        raise InvalidSave("Unreadable progress. Keep the file and inspect the previous generation.") from error


def decode(raw, validate_role):
    if raw is None:
        return {"format": FORMAT, "version": VERSION, "revision": 0, "roles": {}, "settings": {}}
    state = parse(raw)
    validate(state, validate_role, _json_checked=True)
    return state


def sidecar(path, suffix):
    # Custom character files can have different extensions in the same directory.
    return path.with_suffix(suffix) if path == path.with_name(FILENAME) else Path(str(path) + suffix)


def _history(path, directory_profile=False):
    # Keep the directory API's existing layout. Two custom files could both
    # have written its previous name, so neither may adopt those old bytes.
    if directory_profile:
        return sidecar(path, ".previous")
    if path == path.with_name(Path(FILENAME).stem):
        return path.with_suffix(".previous-noext")
    return Path(str(path) + ".previous")


def read(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        # Never silently start over after an interrupted first save or a missing primary.
        candidates = {_history(path), sidecar(path, ".previous")}
        prefixes = tuple(p.name + ".pending-" for p in (path, *candidates))
        if (any(p.exists() for p in candidates) or Path(str(path) + ".tmp").exists()
                or (path.parent.is_dir() and any(p.name.startswith(prefixes) for p in path.parent.iterdir()))):
            raise InvalidSave("Missing progress file. Inspect previous and pending files first.")
        return None


@contextmanager
def exclusive(path):
    # The OS releases the lock if this process exits. Keep the sidecar in place
    # so concurrent writers cannot accidentally lock two different files.
    if not path.parent.is_dir():
        path.parent.mkdir(parents=True, exist_ok=True)
    with sidecar(path, ".lock").open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, PermissionError) as error:
            raise Conflict("Another writer is saving this profile") from error
        yield


def _replace(path, payload):
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name + ".pending-", delete=False)
    try:
        with tmp:
            tmp.write(payload)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name, path)
    except BaseException:
        Path(tmp.name).unlink(missing_ok=True)
        raise


def commit(path, snapshot, draft, load, encode, directory_profile=False):
    """Validate, compare and replace. Return only after the primary has changed."""
    try:
        _json_value(draft)
    except RecursionError as error:
        raise InvalidSave("Cyclic or excessively deep progress data") from error
    previous = load(snapshot)
    # Compare exact JSON types, since Python considers True and 1 equal. A repeat
    # save should leave both the revision and the previous generation untouched.
    if same_json(draft, previous):
        # An unchanged draft is read-only. A different writer could still
        # have committed during the callback, so check the snapshot again.
        if read(path) != snapshot:
            raise Conflict("Progress changed on disk. Reopen and retry the action.")
        return snapshot, previous
    # The serial number also detects an intervening save followed by a change back.
    draft["revision"] = previous["revision"] + 1
    raw = json.dumps(encode(draft, previous), indent=1, allow_nan=False).encode("utf-8")
    # Reload the exact representation, detaching any shared callback values.
    published = load(raw)
    with exclusive(path):
        if read(path) != snapshot:
            raise StaleWrite("Progress changed on disk. Reopen and retry the action.")
        # A previous writer may still own this legacy temporary file.
        # Leave both generations untouched until it has been resolved.
        try:
            Path(str(path) + ".tmp").lstat()
        except FileNotFoundError:
            pass
        else:
            raise FileExistsError("Unresolved temporary save beside the character file")
        if snapshot is not None:
            _replace(_history(path, directory_profile), snapshot)
        _replace(path, raw)
    return raw, published


def recover_file(path, out, load, *, directory_profile=False):
    """Copy one known-good generation to a new profile without repairing in place."""
    previous = _history(path, directory_profile)
    legacy = sidecar(path, ".previous")
    if out in (path, previous, legacy, sidecar(path, ".lock")):
        raise FileExistsError("Choose a new directory for recovered progress")
    if not path.parent.is_dir():
        raise FileNotFoundError("No progress directory to recover")
    with exclusive(path):
        if previous != legacy and not previous.exists() and legacy.exists():
            raise InvalidSave("Ambiguous previous generation. Inspect the legacy file separately.")
        raw = previous.read_bytes()
        load(raw)
    with exclusive(out):
        if read(out) is not None:
            raise FileExistsError("Recovery destination already has progress")
        _replace(out, raw)
