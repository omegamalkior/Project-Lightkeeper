"""Connect the local mission adapter to a verified introductory mission.

The caller owns the mission table. No title matching, inferred map ordering
or player-provided stage numbers. Keep the role screen a separate event.
"""
from copy import copy
import os


def session_class(gate, missions, mission, introductory_keys):
    """Wrap an existing mission session, preserving its journal and validation."""
    base = missions.session_class(gate, mission)
    bindings = dict(introductory_keys)
    if (not set(bindings) <= {gate.LOGIN_STEP_M1, gate.LOGIN_STEP_M2}
            or any(not isinstance(k, str) or not k.strip() for k in bindings.values())
            or len(set(bindings.values())) != len(bindings)):
        raise ValueError("Expected distinct mission keys for M1 and M2 only")
    if mission.key not in bindings.values():
        return base
    if not mission.steps:
        raise ValueError("An introductory mission must have objectives")
    stage = next(s for s, key in bindings.items() if key == mission.key)

    class TutorialMissionSession(base):
        def login_reply(self):
            # OnUnDoneAvatarLogin sees this list before avatar_login. A journal
            # write can outlive the connection before the stage write finishes.
            # Read through the existing validator without selecting a character.
            if os.getenv("DRGATE_SKIP_INTRO") != "1":
                reader = copy(self)
                for role, avatar in gate.DB.avatars().items():
                    if avatar.get("login_step") != stage:
                        continue
                    reader.role = role
                    try:
                        progress = reader.progress()
                    except ValueError:
                        # A malformed journal cannot confirm completion or
                        # prevent a different character from being listed.
                        continue
                    if progress.get("step") == len(mission.steps):
                        gate.DB.complete_tutorial_stage(role, stage)
            return super().login_reply()

        def _active_tutorial(self):
            avatar = gate.DB.avatars().get(self.role)
            return (os.getenv("DRGATE_SKIP_INTRO") != "1" and avatar is not None
                    and avatar.get("login_step") == stage)

        def _resume_completed_mission(self, roleid):
            if self.role != str(roleid) or not self._active_tutorial():
                return False
            # progress() validates the persisted objective, position and reward.
            if self.progress().get("step") != len(mission.steps):
                return False
            return self.tutorial_stage_confirmed(roleid, stage)

        def accept(self):
            return self._active_tutorial() and super().accept()

        def interact(self, step):
            accepted = self._active_tutorial() and super().interact(step)
            if accepted:
                self._resume_completed_mission(self.role)
            return accepted

        def send_tutorial_step(self, roleid, avatar):
            # Recover if the journal was durable but the stage write failed.
            # The next login passes the stage check only once.
            if not self._resume_completed_mission(roleid):
                super().send_tutorial_step(roleid, avatar)

    return TutorialMissionSession
