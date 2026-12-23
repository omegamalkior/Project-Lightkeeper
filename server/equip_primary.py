"""Give an existing offline role a primary weapon. Stop drserver first."""
import argparse
import os
from pathlib import Path
import sys


def _standalone(path):
    # A cached module's DB can point to a different file or an older snapshot.
    if "gate" in sys.modules:
        return sys.modules["gate"].GateDb(str(path))
    previous = os.environ.get("DRGATE_DB")
    os.environ["DRGATE_DB"] = str(path)
    try:
        import gate
        return gate.DB
    finally:
        if previous is None:
            os.environ.pop("DRGATE_DB", None)
        else:
            os.environ["DRGATE_DB"] = previous


def open_inventory(path):
    """Use a single writer for the active file and its recovery generation."""
    server = Path(__file__).resolve().parent
    sys.path.insert(0, str(server))
    try:
        progress = server / "progress"
        if progress.exists():
            if not all((progress / part).is_file() for part in ("__init__.py", "game.py")):
                raise ValueError("Incomplete progress package. Restore it before editing equipment.")
            from progress.game import CharacterStore
            return CharacterStore(path)

        db = _standalone(path)
        if not isinstance(db.data, dict):
            raise ValueError("Invalid character save.")
        if "lightkeeper_progress" in db.data:
            raise ValueError("This save requires the shared progress package. No equipment changed.")
        if not all(callable(getattr(db, name, None)) for name in
                   ("primary_weapon", "equip_primary", "grant_and_equip_primary")):
            raise ValueError("This server does not support saved primary weapons.")
        return db
    finally:
        sys.path.pop(0)


def _section(parent, key):
    value = parent.get(key, {})
    if not isinstance(value, dict):
        raise ValueError("Invalid saved equipment. No equipment changed.")
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="Existing local character save")
    parser.add_argument("role", help="Saved role ID")
    parser.add_argument("character", type=int, help="Selected playable character ID")
    parser.add_argument("copy_id", help="Unique local award ID. Reuse for retries.")
    parser.add_argument("definition", type=int, help="Primary weapon definition ID")
    parser.add_argument("--equip-owned", action="store_true",
                        help="Switch to an owned copy without granting anything.")
    args = parser.parse_args()
    if not args.database.is_file():
        parser.error("Choose an existing local character save.")
    if not args.copy_id.strip() or not all(0 < n <= 0x7fffffff for n in (args.character, args.definition)):
        parser.error("Expected a nonblank copy ID and positive 32-bit character and weapon IDs.")
    try:
        db = open_inventory(args.database.resolve())
        state = _section(_section(db.data, "equipment_v1"), args.role)
        weapons = _section(state, "weapons")
        _section(state, "primary")
        # bool and float can compare equal to an integer but cannot be read back as a weapon.
        if args.equip_owned or args.copy_id in weapons:
            saved = weapons.get(args.copy_id)
            if type(saved) is not int or saved != args.definition:
                parser.error("No matching weapon in this role's bag.")
        if args.equip_owned:
            db.equip_primary(args.role, args.character, args.copy_id)
        elif not db.grant_and_equip_primary(args.role, args.character, args.copy_id, args.definition):
            print("Award already recorded. Selection unchanged.")
            return
        restored = type(db)(db.path).primary_weapon(args.role, args.character)
    except (ImportError, ValueError, OSError, RuntimeError) as exc:
        parser.error(str(exc))
    if restored != (args.copy_id, args.definition):
        raise RuntimeError("Equipment was not restored")
    print("Primary weapon saved and verified on the local server. Client display is unverified.")


if __name__ == "__main__":
    main()
