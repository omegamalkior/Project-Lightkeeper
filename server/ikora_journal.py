"""Opt-in, local Ikora journal admission experiment. No overlay or game assets. -AA"""
import json
import os
from pathlib import Path


PREVIOUS = 10156
IKORA = 10157
ACCEPTED = 2
CREATION_DONE = 30
# The activation node leads to this position objective. The activation
# marker itself has no journal text and is not a playable objective.
FIRST_OBJECTIVE = "PnMNYdxFfMKp4z4uNzMWJM"
# The position node's own index, independent of its order in the table.
FIRST_INDEX = 1


def prepare(server_dir):
    """Only the explicit trial may start at the previous mission's checkpoint."""
    if os.environ["LIGHTKEEPER_IKORA_JOURNAL"] != "after-10156":
        raise ValueError("Expected LIGHTKEEPER_IKORA_JOURNAL=after-10156")
    if os.environ.get("LIGHTKEEPER_HAVEN_TRIAL") or os.environ.get("LIGHTKEEPER_HAVEN_PANEL"):
        raise ValueError("Run the journal trial with both Haven panel options unset.")
    overrides = json.loads(os.environ.get("DRGATE_PROPS") or "{}")
    if not isinstance(overrides, dict) or "uid" in overrides:
        raise ValueError("The journal trial needs the selected character's own uid.")
    if (os.environ.get("DRGATE_AVATAR", "1") != "1"
            or os.environ.get("DRGATE_PROPS_IN", "aoi") != "aoi"
            or os.environ.get("DRGATE_SPACENO", "100101") != "100101"
            or os.environ.get("DRGATE_AVATAR_CLASS", "PlayerAvatar") != "PlayerAvatar"):
        raise ValueError("The journal trial requires the default Haven avatar and AOI properties.")
    folder = Path(server_dir).resolve().parent / "runtime" / "ikora-journal"
    folder.mkdir(parents=True, exist_ok=True)
    os.environ["DRGATE_DB"] = str(folder / "avatars.json")


def _admit_draft(data, role):
    """Return (accepted, changed). Replace only the draft's journal section."""
    avatar = data["avatars"].get(role)
    if not isinstance(avatar, dict):
        return False, False
    # Creation can reserve a role before the player finishes it. Legacy
    # records omit this field and the server treats them as complete.
    step = avatar.get("login_step", CREATION_DONE)
    if type(step) is not int or step != CREATION_DONE:
        return False, False
    journals = data.get("ikora_journals", {})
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
        return False, False
    if "active" in record:
        return type(record["active"]) is int and record["active"] == IKORA, False
    data["ikora_journals"] = {**journals, role: {**record, "active": IKORA}}
    return True, True


def admit(db, role):
    """Publish only a persisted admission or an already active quest."""
    if callable(getattr(type(db), "transact", None)):
        # CharacterStore exposes read-only data. Check eligibility on the
        # store's own draft, so a refused commit never counts as admission.
        resumed = False

        def update(draft):
            nonlocal resumed
            accepted, changed = _admit_draft(draft, role)
            resumed = accepted and not changed
            return changed

        return db.transact(update) is True or resumed

    # The original store publishes a replacement on save.
    before = db.data
    draft = before.copy()
    accepted, changed = _admit_draft(draft, role)
    if not changed:
        return accepted
    db.data = draft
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
            node = {"nodeID": FIRST_OBJECTIVE, "idx": FIRST_INDEX,
                    "finished": False, "customData": {}}
            task = {"taskID": IKORA, "taskAcceptStatus": ACCEPTED, "firstShow": 1,
                    "nodeMap": {FIRST_OBJECTIVE: node},
                    "currentNodeIdxs": [FIRST_INDEX], "finishIdxs": []}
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
