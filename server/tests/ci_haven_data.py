"""Generate synthetic archive inputs for the offline dialogue tests only."""
import ast
import json
import sys
from pathlib import Path


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream)


def create(output):
    # Read the branch's declared identifiers without executing the server.
    src = Path(__file__).resolve().parents[1] / "mission.py"
    loader = next(n for n in ast.parse(src.read_bytes()).body
                  if isinstance(n, ast.FunctionDef) and n.name == "load_archive")
    names = {"prefix", "order", "title_key", "groups", "base", "readings"}
    schema = {n.targets[0].id: ast.literal_eval(n.value) for n in loader.body
              if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)
              and n.targets[0].id in names}
    prefix = schema["prefix"]
    text = {prefix + schema["title_key"] + ".Data.taskTitle": "Sample",
            "TID_CA.TargetListenData.71.desc": "Complete primary quest Sample",
            "TID_CA.GMCommandData.Role: River-81.cmdName": "Test",
            "TID_CA.ReliquaryData.81.powerTeamDes": "Test"}
    steps = ["Start", "Walk", "Visit Hill", "Meet River", "Return to River"]
    for node, step in zip(schema["order"], steps, strict=True):
        text[prefix + node + ".nodeTitle"] = "Sample"
        text[prefix + node + ".nodeDesc"] = step
    for i, (group, refs) in enumerate(zip(schema["groups"], schema["readings"], strict=True)):
        scene = schema["base"] + group
        text[f"TID_CA.MovieSummaryData.{scene}.movieSummary"] = f"Scene {i}"
        for j, ref in enumerate(refs):
            text[f"TID_DIALOG.{scene}.{ref[1:]}.content"] = f"Sample {i}-{j}"
    for kind in ("Idle", "Greeting", "Goodbye"):
        text[f"TID_DIALOG.System_NpcVO_RADEGAST_NpcInteract_{kind}.test.content"] = kind
    entities = {}
    for i, name in enumerate(("", "River", "Hill", "River")):
        key = str(i)
        text[f"TID_CA.NpcPrefab.{key}.Property.name"] = name
        entities[key] = {"Type": "Npc" if i else "BornPoint", "Edit": {},
                         "PrefabID": key, "Interact": {"radarRange": 3},
                         "Property": {"position": [10 * (i + 1) ** 2, 5, 8]}}
    write(output / "configs/GameConfig/LangExData/en/en.json", text)
    write(output / "prefabs-json/Client/Ets_bin/NPQ-D1-07.json", {"Entities": entities})


if __name__ == "__main__":
    create(Path(sys.argv[1]))
