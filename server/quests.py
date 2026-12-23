"""The quests of the story (docs/quests.md). The game has a script for each one (TaskFlowData/taskData_<id>): its steps,
what each one waits for and which one follows. The client shows the step that the server starts, and tells when the
player has done it. The scripts are read from the user's own copy (runtime/tables/taskData_<id>.json, tools/livetable.py);
without them there are no quests."""
import functools
import math

import combat
import gate

FIRST = 10001  # The City of Light, the quest after the prologue
ACCEPTED = 2  # UConst.TaskAcceptStatus
TASK_DIALOG, FROM_TASK = 1, 2  # UConst.InteractUIChoiceEnum, DialogFromEnum
NEAR = 4.0  # metres; ours
END_SUCCESS = 0  # EndTaskNodeFromServer: the step ends with its message on the screen
SILENT = "TaskActivate", "TaskDelay"  # steps that are the server's own: nothing for the player to do


@functools.lru_cache(None)
def script(quest):
    return gate.game_table(f"taskData_{quest}")


def listener(target):
    """What a TaskTargetListen waits for: an event, its condition and how often."""
    return combat.table("TargetListenData").get(str(target), {})


@functools.lru_cache(None)
def characters():
    """NpcEtsExportData by the key that the level scripts and the steps use."""
    return {npc["entityKey"]: npc for npc in combat.table("Ets2Data/NpcEtsExportData").values()}


def place_of(node):
    """The map a step happens in. The scripts leave out the last two digits of the open maps (1001: Haven, 100101)."""
    param = node["Param"]
    space = param.get("dungeonID") or param.get("guideTargetSpaceNo") or 0
    if space <= 0:
        space = next((e["spaceno"] for e in param.get("ets_spacenos", [])), 0)
    return space * 100 + 1 if 0 < space < 10000 else space


def _quest_id(quest):
    """Parse a quest ID as int; reject booleans and non-numeric keys."""
    if type(quest) is int:
        return quest
    if type(quest) is str and quest.isascii() and quest.isdecimal():
        return int(quest)
    return None


def _finite_pos(position):
    return (isinstance(position, (list, tuple)) and len(position) == 3
            and all(type(v) in (int, float) and math.isfinite(v) for v in position))


class Quests:
    """The quests of a session's player. Saved: {quest: {"node": step, "done": [idx of the finished ones], "count": how
    often the event of a TaskTargetListen has happened}} in avatar["quests"], the finished ones in avatar["questsDone"]."""
    def __init__(self, session):
        self.session = session
        self.fresh = set()
        self.people = {}  # entity id -> its key in the level script
        self.talks = {}  # opened dialogue -> (quest, node)
        self.told = set()  # quests whose current step the client has got since the login

    def active(self):
        return self.session.avatar.setdefault("quests", {})

    def _active_ids(self):
        quests = self.session.avatar.get("quests")
        if not isinstance(quests, dict):
            return []
        return [qid for key in list(quests) if (qid := _quest_id(key)) is not None]

    def clear_inactive_selection(self):
        avatar = self.session.avatar
        selected = avatar.get("topTask")
        if selected and str(selected) not in avatar.get("quests", {}):
            del avatar["topTask"]

    def can_guide(self, quest):
        # Keep saved progress when a definition is temporarily unavailable.
        qid = _quest_id(quest)
        if qid is None:
            return False
        quests = self.session.avatar.get("quests")
        if not isinstance(quests, dict):
            return False
        saved = quests.get(str(qid))
        if (not isinstance(saved, dict) or type(saved.get("node")) not in (str, int)
                or not isinstance(saved.get("done"), list)):
            return False
        flow = script(qid)
        return bool(flow and saved["node"] in flow.get("NodeData", {}))

    def call(self, method, *args):
        self.session.entity_call(method, *args, eid=self.session.avatar_id)

    def node(self, quest):
        qid = _quest_id(quest)
        return script(qid)["NodeData"][self.active()[str(qid)]["node"]]

    # ---- the state the client has of a quest ----
    def custom(self, quest):
        param, count = self.node(quest)["Param"], self.active()[str(quest)].get("count", 0)
        if "targetID" not in param:
            return {}
        done = count >= listener(param["targetID"]).get("targetValue", 1)
        # waitHud: the client reports the step once the player is back at the main screen (_TryFinishWhenBackMain)
        return {"targetProcess": {param["targetID"]: count}, "waitHud": int(done)}

    def record(self, quest, custom=None):
        saved = self.active()[str(quest)]
        if custom is None:
            custom = self.custom(quest)
        return {"taskID": quest, "taskAcceptStatus": ACCEPTED, "firstShow": True, "finishIdxs": saved["done"],
                "nodeMap": {saved["node"]: {"nodeID": saved["node"], "customData": custom}}}

    # ---- the course of a quest ----
    def prepare(self):
        """Before the characters of a place are created: a new player gets the first quest. Its people must be known by then
        (doubles)."""
        for dialog in list(self.talks):
            self.session.set_attr(self.session.avatar_id, ["Dialog_dialogData", dialog], None)
            self.talks.pop(dialog, None)
        self.people = {}
        self.fresh = set()  # quests to be announced
        if not self.session.dungeon:
            self.clear_inactive_selection()
        if not self.session.dungeon and not self.session.avatar.get("quests") and str(FIRST) not in self.session.avatar.get("questsDone", {}):
            self.take(FIRST)

    def arrive(self):
        """The player is in another place, or has logged in."""
        if self.session.dungeon:
            return
        started = False
        for quest in self._active_ids():
            if not self.can_guide(quest):
                if not script(quest):
                    self.missing(quest)
                continue
            self.show_people(quest)
            self.start(quest, first=quest in self.fresh, recover=quest not in self.fresh, offer=False)
            started = True
        if started:
            self.offer()

    def missing(self, quest):
        self.session.log(f"quest {quest}: no runtime/tables/taskData_{quest}.json (docs/quests.md)")

    def take(self, quest):
        """The quest is the player's from now on."""
        if not script(quest):
            self.missing(quest)
            return False
        self._save_step(quest, start=script(quest)["StartNodeID"])
        self.fresh.add(quest)
        return True

    def accept(self, quest):
        """The same for a player who is in the place already."""
        if self.take(quest):
            self.show_people(quest)
            self.start(quest, first=True)

    def load(self, quest):
        """The client loads the script of a quest when the player gets it, whatever its steps: tools/livetable.py can read
        it then. An experiment for a session that is thrown away: the quest stays on the client without a step."""
        self.session.set_attr(self.session.avatar_id, ["Task_taskData", quest], {
            "taskID": quest, "taskAcceptStatus": ACCEPTED, "firstShow": True, "finishIdxs": [], "nodeMap": {}})
        self.call("Task.AcceptTask", quest)

    def _save_step(self, quest, *, start=None, finishing=False, reward=()):
        """Commit an admission, departure or finish before sending its events."""
        avatar, key = self.session.avatar, str(quest)
        fields = ("quests", "questsDone", "topTask")
        before = {name: avatar[name] for name in fields if name in avatar}
        active = dict(avatar.get("quests", {}))
        if start is None:
            # leave_node mutates the current record and its history.
            saved = active[key]
            active[key] = dict(saved, done=list(saved["done"]))
        else:
            active[key] = {"node": start, "done": []}

        avatar["quests"] = active
        try:
            if start is None:
                self.leave_node(quest)
            seen = {active[key]["node"]}
            while self.node(quest)["Type"] in SILENT:
                self.leave_node(quest)
                current = active[key]["node"]
                if current in seen:
                    raise ValueError(f"quest {quest}: cyclic silent node {current!r}")
                seen.add(current)
            ended = finishing and self.node(quest)["Type"] == "TaskFinishNode"
            if ended:
                # A terminal node cannot accept another arrival after a restart.
                active.pop(key)
                avatar["questsDone"] = {**avatar.get("questsDone", {}), key: 1}
                self.clear_inactive_selection()
            if reward:
                # The award and the new node must survive the same save.
                notify = self.session.rewards.save_quest_award(*reward)
            else:
                gate.DB.save()
                notify = None
        except Exception:
            for name in fields:
                if name in before:
                    avatar[name] = before[name]
                else:
                    avatar.pop(name, None)
            raise
        return ended, notify

    def leave_node(self, quest):
        saved, node = self.active()[str(quest)], self.node(quest)
        if "idx" in node["Param"]:
            saved["done"].append(node["Param"]["idx"])
        following = node["Output"]["__out__"]
        if len(following) > 1:
            self.session.log(f"quest {quest}: {saved['node']} goes on in {len(following)} ways, only the first is followed")
        saved["node"] = following[0]
        saved.pop("count", None)

    def start(self, quest, first=False, recover=False, *, offer=True):
        """The client gets the step the quest is at."""
        session, saved, node = self.session, self.active()[str(quest)], self.node(quest)
        custom = self.custom(quest)
        session.set_attr(session.avatar_id, ["Task_taskData", quest], self.record(quest, custom))
        if quest not in self.told or "topTask" not in session.avatar:
            if not session.avatar.get("topTask"):
                session.avatar["topTask"] = quest
            # Announce the selection only after its own objective record.
            if str(session.avatar["topTask"]) == str(quest):
                session.set_props(session.avatar_id, {"Task_topTask": session.avatar["topTask"]})
            self.told.add(quest)
        if first:  # the banner with its name
            self.call("Task.AcceptTask", quest)
        self.call("Task.StartTaskNodeFromServer", quest, saved["node"], {"customData": custom}, recover, not recover)
        session.log(f"quest {quest}: {node['Type']} {saved['node']}")
        self.show_things(quest, node)
        if offer:
            self.offer()
        if node["Type"] == "TaskTeleport":
            self.travel(quest, node)

    def finish(self, quest, node_id):
        """The player has done a step."""
        if not self.can_guide(quest):
            return
        quest = _quest_id(quest)
        saved = self.active().get(str(quest))
        if saved is None or saved["node"] != node_id:  # it tells us again until it has the next one
            return
        param = self.node(quest)["Param"]
        ended, notify = self._save_step(quest, finishing=True, reward=param.get("reward"))

        def end_step():
            self.call("Task.EndTaskNodeFromServer", quest, node_id, END_SUCCESS)

        if notify is None:
            end_step()
        else:
            notify(end_step)
        if ended:
            self._announce_completion(quest)
        else:
            self.start(quest)

    def complete(self, quest):
        """Commit quest completion atomically and announce it to the client."""
        avatar, key = self.session.avatar, str(quest)
        if key not in avatar.get("quests", {}) and key in avatar.get("questsDone", {}):
            return
        fields = ("quests", "questsDone", "topTask")
        before = {name: avatar[name] for name in fields if name in avatar}
        active = dict(avatar.get("quests", {}))
        active.pop(key, None)
        avatar["quests"] = active
        avatar["questsDone"] = {**avatar.get("questsDone", {}), key: 1}
        self.clear_inactive_selection()
        try:
            gate.DB.save()
        except Exception:
            for name in fields:
                if name in before:
                    avatar[name] = before[name]
                else:
                    avatar.pop(name, None)
            raise
        self._announce_completion(quest)

    def _announce_completion(self, quest):
        session = self.session
        qid = _quest_id(quest)
        if qid is not None:
            self.told.discard(qid)
        self.told.discard(quest)
        session.set_attr(session.avatar_id, ["Task_finishedTaskRecord", quest], 1)
        session.set_attr(session.avatar_id, ["Task_taskData", quest], None)
        session.log(f"quest {quest}: finished")
        flow = script(qid if qid is not None else quest) or {}
        for following in flow.get("TaskData", {}).get("postTask", []):
            nxt = _quest_id(following)
            if nxt is not None and str(nxt) not in session.avatar.get("quests", {}) and str(nxt) not in session.avatar.get("questsDone", {}):
                self.accept(nxt)

    def props(self):
        """What the client has to know from the login on."""
        done = {qid: 1 for q in self.session.avatar.get("questsDone", {}) if (qid := _quest_id(q)) is not None}
        return {"Dialog_dialogData": {}, "Task_finishedTaskRecord": done}

    # ---- people ----
    def cast(self, quest):
        """Who the player talks to in this quest: his key in the level script, for the map he is in."""
        return {key for node in script(quest)["NodeData"].values() if place_of(node) == self.session.spaceno
                for key in ((node["Param"].get("npc") or {}).get("entity") or ())}

    def doubles(self):
        """Characters that are somewhere else because of a quest (NpcPrefab keys): not in their usual place as well."""
        if getattr(self.session, "dungeon", False):
            return set()
        people = characters()
        return {people[key]["prefabID"] for quest in self._active_ids() if self.can_guide(quest)
                for key in self.cast(quest) if key in people}

    def show_people(self, quest):
        people, shown = characters(), set(self.people.values())
        for key in self.cast(quest):
            if key in people and key not in shown:
                if eid := self.session.create_character(people[key], quest=True):
                    self.people[eid] = key
                    shown.add(key)

    def show_things(self, quest, node):
        """What one can use in this step (TaskAutoAddInteractComponent), such as the way into a mission."""
        added_cfgs = node["Param"].get("autoAddInteract_cfgs")
        if not added_cfgs or place_of(node) != self.session.spaceno:
            return
        ets, shown = combat.table("Ets2Data/PyNeedEtsData"), set(self.people.values())
        for added in added_cfgs:
            script_name = added["target"]["name"]
            by_key = ets.get(script_name, {})
            for key in added["target"]["entity"]:
                thing = by_key.get(key)
                if thing is None or key in shown:
                    continue
                cfgs = [gate.interact_cfg(c["interactID"], c["jumpToPanelID"]) for c in added["cfgs"]]
                self.people[self.session.create_in_space(thing["entityType"], {
                    "belongEtsName": script_name, "entityKey": key, "Interact_cfgs": cfgs}, thing["position"])] = key
                shown.add(key)

    def offer(self):
        """The client asks for the choices of a character only when the player comes near him. If he is there already, they
        have to change with the step."""
        pos = getattr(self.session, "position", None)
        if not pos or not self.people:
            return
        people = characters()
        for eid, key in self.people.items():
            npc = people.get(key)
            if npc is not None and math.dist(pos, npc["position"]) < NEAR:
                self.call("InteractAvatar.OnReciveInteractChoiceList", eid.decode(), self.choices(eid), 0)

    def choices(self, eid):
        """What the quests add to the choices of a character (InteractPlayerComponent.OnReciveInteractChoiceList)."""
        speaker = self.people.get(eid, "")
        if not speaker:
            return []
        found = []
        for quest in self._active_ids():
            if not self.can_guide(quest):
                continue
            node = self.node(quest)
            param = node.get("Param", {})
            dialog = param.get("dialogID")
            entities = (param.get("npc") or {}).get("entity") or ()
            if node.get("Type") == "TaskTalk" and dialog is not None and speaker in entities:
                found.append({"uiType": TASK_DIALOG, "id": dialog, "fromType": FROM_TASK, "interactData": {},
                              "taskNodeID": self.active()[str(quest)]["node"], "taskID": quest})
        return found

    def talk(self, dialog, who):
        """The player has chosen to talk about a quest. A conversation begins when it appears in Dialog_dialogData
        (DialogComponent._OnDialogDictSet)."""
        if dialog in self.talks:
            return
        for choice in self.choices(who):
            if choice["id"] == dialog:
                self.session.set_attr(self.session.avatar_id, ["Dialog_dialogData", dialog],
                                      {"id": dialog, "fromType": FROM_TASK, "taskID": choice["taskID"],
                                       "taskNodeID": choice["taskNodeID"], "entityID": who.decode()})
                self.talks[dialog] = (choice["taskID"], choice["taskNodeID"])
                return

    def talked(self, dialog):
        """The conversation is over."""
        if dialog not in self.talks:  # deleting what is not there is an error for the client
            return
        self.session.set_attr(self.session.avatar_id, ["Dialog_dialogData", dialog], None)
        # Only the published choice may finish. finish checks the original node.
        quest, node_id = self.talks.pop(dialog)
        if self.can_guide(quest):
            self.finish(quest, node_id)

    # ---- the other steps ----
    def event(self, name, **facts):
        """Something has happened that a TaskTargetListen may wait for (TargetListenData)."""
        for quest in self._active_ids():
            if not self.can_guide(quest):
                continue
            param = self.node(quest)["Param"]
            if "targetID" not in param:
                continue
            saved, wanted = self.active()[str(quest)], listener(param["targetID"])
            if wanted.get("listenEvent") == name and all(facts.get(k) == v for k, v in wanted.get("condition", {}).items()):
                had, previous = "count" in saved, saved.get("count")
                saved["count"] = (previous or 0) + 1
                try:
                    gate.DB.save()
                except Exception:
                    if had:
                        saved["count"] = previous
                    else:
                        saved.pop("count", None)
                    raise
                saved = self.active()[str(quest)]
                self.session.set_attr(self.session.avatar_id, ["Task_taskData", quest], self.record(quest))
                self.call("Task.UpdateTaskNodeFromServer", quest, saved["node"], {"customData": self.custom(quest)})

    def travel(self, quest, node):
        """The quest brings the player somewhere."""
        session, param, node_id = self.session, node["Param"], self.active()[str(quest)]["node"]
        if place_of(node) == session.spaceno:
            session.teleport(param["position"], param.get("direction", 0.0))
            self.finish(quest, node_id)
        else:  # the next step begins when he gets there
            ended, notify = self._save_step(quest, finishing=True, reward=param.get("reward"))
            if notify is not None:
                notify(lambda: None)
            session.enter_space(place_of(node), param["position"], param.get("direction", 0.0))
            if ended:
                self._announce_completion(quest)

    def follow(self, quest):
        """The player wants to be brought to the step (its line on the screen, or its mark on the map)."""
        if not self.can_guide(quest):
            return
        qid = _quest_id(quest)
        node = self.node(qid)
        space = place_of(node)
        if not space:
            return
        param = node.get("Param") or {}
        npc = param.get("npc")
        entities = npc.get("entity", ()) if isinstance(npc, dict) else ()
        if entities:
            people = characters()
            keys = [k for k in entities if k in people]
            position = people[keys[0]]["position"] if keys else param.get("position")
        else:
            position = param.get("position")
        if not _finite_pos(position):
            return
        self.session.enter_space(space, position, 0.0)  # right there: beside it there may be no ground


class Handlers:
    """The client's calls about quests, for GateSession."""
    def cs_Task__TryFinishTaskNode(self, eid, quest, node, *rest):
        if self.quests.can_guide(quest):
            qid = _quest_id(quest)
            kind = self.quests.node(qid)["Type"]
            if kind in ("TaskTargetPos", "TaskTargetListen"):  # the others are for us to say
                self.quests.finish(qid, node)

    def cs_Task__SetTopTask(self, eid, quest, *rest):
        if quest == 0 and type(quest) is int:
            pass
        elif not quest or not self.quests.can_guide(quest):
            return
        had, previous = "topTask" in self.avatar, self.avatar.get("topTask")
        self.avatar["topTask"] = quest
        try:
            gate.DB.save()
        except Exception:
            if had:
                self.avatar["topTask"] = previous
            else:
                self.avatar.pop("topTask", None)
            raise
        self.set_props(self.avatar_id, {"Task_topTask": quest})

    def cs_Task__TryTeleport(self, eid, quest, *rest):
        self.quests.follow(quest)

    def cs_Dialog__PlayDialog(self, eid, dialog, *rest):  # eid: the character
        self.quests.talk(dialog, eid)

    def cs_Dialog__FinishDialog(self, eid, dialog, *rest):
        self.quests.talked(dialog)
