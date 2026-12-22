"""Opt-in, local Ikora journal admission experiment. No overlay or game assets. -AA"""
import os
from pathlib import Path


PREVIOUS = 10156
IKORA = 10157
ACCEPTED = 2
# The activation node leads to this position objective. The activation
# marker itself has no journal text and is not a playable objective.
FIRST_OBJECTIVE = "PnMNYdxFfMKp4z4uNzMWJM"


def prepare(server_dir):
    """Only the explicit trial may start at the previous mission's checkpoint."""
    if os.environ["LIGHTKEEPER_IKORA_JOURNAL"] != "after-10156":
        raise ValueError("Expected LIGHTKEEPER_IKORA_JOURNAL=after-10156")
    if os.environ.get("LIGHTKEEPER_HAVEN_TRIAL") or os.environ.get("LIGHTKEEPER_HAVEN_PANEL"):
        raise ValueError("Run the journal trial with both Haven panel options unset.")
    if (os.environ.get("DRGATE_AVATAR", "1") != "1"
            or os.environ.get("DRGATE_PROPS_IN", "aoi") != "aoi"
            or os.environ.get("DRGATE_SPACENO", "100101") != "100101"
            or os.environ.get("DRGATE_AVATAR_CLASS", "PlayerAvatar") != "PlayerAvatar"):
        raise ValueError("The journal trial requires the default Haven avatar and AOI properties.")
    folder = Path(server_dir).resolve().parent / "runtime" / "ikora-journal"
    folder.mkdir(parents=True, exist_ok=True)
    os.environ["DRGATE_DB"] = str(folder / "avatars.json")


def admit(db, role):
    """Commit once before publishing to a client. Never advance a completed quest."""
    if role not in db.data["avatars"]:
        return False
    journals = db.data.get("ikora_journals", {})
    # Only this isolated test database starts after the prerequisite. Existing
    # records must qualify on their own, even if the character reconnects.
    if not isinstance(journals, dict):
        raise ValueError("Invalid journal store")
    record = journals.get(role, {"completed": [PREVIOUS]})
    if not isinstance(record, dict):
        raise ValueError("Invalid character journal")
    done = record.get("completed")
    if not isinstance(done, list) or any(type(n) is not int for n in done):
        raise ValueError("Invalid journal history")
    if PREVIOUS not in done or IKORA in done:
        return False
    if "active" in record:
        return type(record["active"]) is int and record["active"] == IKORA
    before = db.data
    db.data = {**before, "ikora_journals": {**journals, role: {**record, "active": IKORA}}}
    try:
        db.save()
    except Exception:
        db.data = before
        raise
    return True


def install(gate):
    finish = "Task.TryFinishTaskNode"
    gate.RPC_NAMES.setdefault(gate.rpc_index(finish), finish)

    class JournalSession(gate.GateSession):
        journal_avatar = None

        def area_create(self, cls, props=None):
            if cls != "PlayerAvatar":
                return super().area_create(cls, props)
            self.journal_avatar = None
            if not props or type(props.get("uid")) is not int:
                return super().area_create(cls, props)
            if "Task_taskData" in props or not admit(gate.DB, str(props["uid"])):
                return super().area_create(cls, props)

            # The client reads the current node from the initial avatar map
            # during PostInit. Sending a second node start could run it twice.
            node = {"nodeID": FIRST_OBJECTIVE, "finished": False, "customData": {}}
            task = {"taskID": IKORA, "taskAcceptStatus": ACCEPTED, "firstShow": 1,
                    "nodeMap": {FIRST_OBJECTIVE: node}, "finishIdxs": []}
            eid = super().area_create(cls, dict(props, Task_taskData={IKORA: task}))
            # Initialize the new client entity, even on reconnect. This does
            # not complete an objective, replay a reward or require F8.
            self.entity_call("Task.AcceptTask", IKORA, eid=eid)
            self.journal_avatar = eid
            return eid

        def cs_Task__TryFinishTaskNode(self, eid, *args):
            # Observation only. The request does not establish arrival.
            if (self.journal_avatar is None or eid != self.journal_avatar
                    or len(args) != 3 or type(args[0]) is not int or args[0] != IKORA
                    or args[1] != FIRST_OBJECTIVE):
                return
            self.log("Ikora journal received the first objective finish request. No progress awarded.")
            self.journal_avatar = None

    gate.GateSession = JournalSession
