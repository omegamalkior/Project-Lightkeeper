"""Give an existing offline role a primary weapon. Stop drserver first."""
import argparse
import os
from pathlib import Path
import sys


def open_inventory(path):
    """Use a single writer for the active file and its recovery generation."""
    server = Path(__file__).resolve().parent
    sys.path.insert(0, str(server))
    progress = server / "progress"
    if progress.exists():
        if not all((progress / part).is_file() for part in ("__init__.py", "game.py")):
            raise ValueError("Incomplete progress package. Restore it before editing equipment.")
        from progress.game import CharacterStore
        return CharacterStore(path)

    # The standalone writer does not advance the shared revision or backup.
    os.environ["DRGATE_DB"] = str(path)
    import gate
    if "lightkeeper_progress" in gate.DB.data:
        raise ValueError("This save requires the shared progress package. No equipment changed.")
    return gate.DB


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
    try:
        db = open_inventory(args.database.resolve())
        if args.equip_owned:
            state = db.data.get("equipment_v1", {}).get(args.role, {})
            if state.get("weapons", {}).get(args.copy_id) != args.definition:
                parser.error("No matching weapon in this role's bag.")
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
