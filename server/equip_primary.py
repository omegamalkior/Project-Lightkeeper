"""Give an existing offline role a primary weapon. Stop drserver first."""
import argparse
import os
from pathlib import Path
import sys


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
    os.environ["DRGATE_DB"] = str(args.database.resolve())
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import gate

    try:
        if args.equip_owned:
            state = gate.DB.data.get("equipment_v1", {}).get(args.role, {})
            if state.get("weapons", {}).get(args.copy_id) != args.definition:
                parser.error("No matching weapon in this role's bag.")
            gate.DB.equip_primary(args.role, args.character, args.copy_id)
        elif not gate.DB.grant_and_equip_primary(args.role, args.character, args.copy_id, args.definition):
            print("Award already recorded. Selection unchanged.")
            return
    except (ValueError, OSError, RuntimeError) as exc:
        parser.error(str(exc))
    restored = gate.GateDb(gate.DB.path).primary_weapon(args.role, args.character)
    if restored != (args.copy_id, args.definition):
        raise RuntimeError("Equipment was not restored")
    print("Primary weapon saved and verified on the local server. Client display is unverified.")


if __name__ == "__main__":
    main()
