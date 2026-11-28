"""
Simulator stand-ins for Unitree's services on the robot, so the web app's walking, arm-move
and voice controls can be rehearsed before the robot arrives:

    SimLoco        same methods as r1.loco.Loco, driving MujocoRobot(walking=True)
    SimArmActions  same methods as r1.arm_actions.ArmActions, with a few made-up preset moves

They follow the real services' rules (walking needs Start; the robot's own moves need arm
control off and a standing robot) and raise the same errors, so mistakes show up here first.
The moves themselves are ours, not Unitree's.
"""
from __future__ import annotations

import threading
import time

from r1.arm_actions import ERRORS, RELEASE_ID
from r1.joints import ARM_SDK_JOINTS, JointId
from r1.loco import MAX_VX, MAX_VY, MAX_WZ, Loco
from r1.motion import MotionController
from r1.robot import MotionCancelled, Robot
from r1.state import RobotCommand, RobotState
from simulator.mujoco_robot import FSM_DAMP, FSM_GET_UP, FSM_LIE_DOWN, FSM_STAND, FSM_WALK, MujocoRobot

SHAKE_HAND_ID = 27   # the one preset id Unitree's example names


class _ControllerArms(Robot):
    """Robot API over the stand-in controller's own arm pose, so our gestures can play as its moves."""

    def __init__(self, sim: MujocoRobot) -> None:
        super().__init__()
        self._sim = sim

    def connect(self) -> None: ...
    def disconnect(self) -> None: ...

    def get_state(self) -> RobotState:
        state = RobotState(connected=True)
        for jid, q in self._sim.controller_arms.items():
            state.joints[jid].position = q
        return state

    def controllable_joints(self) -> tuple[JointId, ...]:
        return ARM_SDK_JOINTS   # the legs keep doing whatever the controller does

    def send_command(self, cmd: RobotCommand) -> None:
        super().send_command(RobotCommand({j: c for j, c in cmd.joints.items() if j in ARM_SDK_JOINTS}))
        self._sim.controller_arms = {j: t.position for j, t in self.targets().items()}


def _shake_hand(m: MotionController) -> None:
    J = JointId
    m.robot.move_to_pose({J.R_SHOULDER_PITCH: -0.9, J.R_SHOULDER_ROLL: -0.15, J.R_ELBOW: 0.9}, duration=1.2)


# id → (name, motion, holds the pose at the end until released)
PRESETS = {
    SHAKE_HAND_ID: ("shake_hand", _shake_hand, True),
    901: ("wave", lambda m: m.wave("right", 3), False),
    902: ("hands_up", lambda m: (m.raise_arms(), m.home(1.2)), False),
    903: ("clap", lambda m: m.clap(4), False),
    904: ("flex", lambda m: (m.flex(), m.robot.wait(0.8), m.home(1.2)), False),
}


def _fail(code: int) -> None:
    raise RuntimeError(ERRORS[code])


class SimArmActions:
    def __init__(self, sim: MujocoRobot) -> None:
        self._sim = sim
        self._arms = _ControllerArms(sim)
        self._lock = threading.Lock()
        self.holding: int | None = None

    def list(self) -> tuple[list[dict], list[dict]]:
        presets = [{"id": RELEASE_ID, "name": "release_arm"}]
        presets += [{"id": i, "name": name} for i, (name, _, _) in PRESETS.items()]
        return presets, []

    def run(self, action_id: int) -> None:
        action_id = int(action_id)
        if action_id == RELEASE_ID or action_id == self.holding:
            return self.release()
        if action_id not in PRESETS:
            _fail(7402)
        if self._sim.engaged or not self._lock.acquire(blocking=False):
            _fail(7400)
        try:
            if self.holding is not None:
                _fail(7401)
            if self._sim.fsm not in (FSM_STAND, FSM_WALK):
                _fail(7404)
            name, motion, holds = PRESETS[action_id]
            self._arms.clear_cancel()
            try:
                motion(MotionController(self._arms))
            except MotionCancelled:
                self._sim.controller_arms = {}
                raise
            if holds:
                self.holding = action_id
            else:
                self._sim.controller_arms = {}
        finally:
            self._lock.release()

    def release(self) -> None:
        self.holding = None
        self._arms.clear_cancel()
        try:
            self._arms.move_to_pose({j: 0.0 for j in self._sim.controller_arms}, duration=1.0)
        finally:
            self._sim.controller_arms = {}

    def run_recorded(self, name: str) -> None:
        _fail(7403)   # moves are recorded on the robot itself: the simulator has none

    def stop_recorded(self) -> None: ...

    def cancel(self) -> None:
        """STOP: end a playing move (the arms drop back to the controller's pose)."""
        self._arms.cancel_motion()


class SimLoco:
    ACTIONS = Loco.ACTIONS

    def __init__(self, sim: MujocoRobot, arms: SimArmActions) -> None:
        self._sim = sim
        self._arms = arms
        self.speed_mode = 0

    def move(self, vx: float, vy: float, wz: float) -> None:
        if self._sim.fsm != FSM_WALK and (vx or vy or wz):   # "stand still" is always fine
            raise RuntimeError("the robot only walks after Start")
        clip = lambda v, m: max(-m, min(m, v))
        self._sim.set_walk_velocity(clip(vx, MAX_VX), clip(vy, MAX_VY), clip(wz, MAX_WZ), 1.0)

    def stop(self) -> None: self._sim.set_walk_velocity(0.0, 0.0, 0.0)
    def damp(self) -> None: self._sim.set_fsm(FSM_DAMP)
    def stance(self) -> None: self._sim.set_fsm(FSM_STAND)
    def start(self) -> None: self._sim.set_fsm(FSM_WALK)
    def lie_down(self) -> None: self._sim.set_fsm(FSM_LIE_DOWN)

    def stand_up(self) -> None:
        self._sim.set_fsm(FSM_GET_UP)
        time.sleep(1.0)
        self._sim.set_fsm(FSM_STAND)

    def wave_hand(self) -> None:
        threading.Thread(target=self._try, args=(901,), daemon=True).start()

    def shake_hand(self) -> None:
        # offer the hand, then withdraw it, like the real one
        threading.Thread(target=self._try, args=(SHAKE_HAND_ID,), daemon=True).start()

    def _try(self, action_id: int) -> None:
        try:
            self._arms.run(action_id)
        except (RuntimeError, MotionCancelled):
            pass

    def set_speed_mode(self, mode: int) -> None:
        self.speed_mode = int(mode)

    def fsm(self) -> int:
        return self._sim.fsm

    def controller_mode(self) -> str:
        return "simulator stand-in"
