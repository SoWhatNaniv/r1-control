"""The simulator's walking stand-in, arm control while walking, and the robot's own moves."""
import math

import pytest

from r1 import JointId as J
from r1.arm_actions import ERRORS, RELEASE_ID
from simulator.mujoco_robot import FSM_DAMP, FSM_STAND, FSM_WALK, MujocoRobot
from simulator.pretend import SHAKE_HAND_ID, SimArmActions, SimLoco


@pytest.fixture
def walker():
    robot = MujocoRobot(viewer=False, walking=True)
    arms = SimArmActions(robot)
    return robot, SimLoco(robot, arms), arms


def test_walks_only_after_start(walker):
    robot, loco, _ = walker
    with pytest.raises(RuntimeError, match="Start"):
        loco.move(0.4, 0, 0)
    loco.start()
    loco.move(0.4, 0, 0)
    robot.step(500)   # 1 s
    x, y, heading = robot._base
    assert 0.3 < x < 0.45 and abs(y) < 0.01
    assert robot.get_state().base_pose[0] == pytest.approx(x, abs=0.01)


def test_walk_command_runs_out_after_a_second(walker):
    """Like the real controller: if the app stops sending, the robot stops."""
    robot, loco, _ = walker
    loco.start()
    loco.move(0.4, 0, 0)
    robot.step(1500)
    assert robot._base[0] == pytest.approx(0.4, abs=0.02)


def test_legs_step_while_walking(walker):
    robot, loco, _ = walker
    loco.start()
    knees = []
    for _ in range(20):
        loco.move(0.4, 0, 0)
        robot.step(50)
        knees.append(robot.get_state().joints[J.L_KNEE].position)
    assert max(knees) > 0.3


def test_damp_makes_the_legs_limp(walker):
    robot, loco, _ = walker
    loco.damp()
    robot.step(1000)
    assert robot.fsm == FSM_DAMP
    assert abs(robot.get_state().joints[J.L_HIP_PITCH].position) > math.radians(5)   # hangs, not held


def test_arm_control_blends_upper_body_and_skips_legs(walker):
    robot, _, _ = walker
    with pytest.raises(RuntimeError, match="Arm control is off"):
        robot.set_joints({J.R_ELBOW: 1.0})
    robot.engage()
    robot.set_joints({J.R_SHOULDER_PITCH: -1.5, J.HEAD_YAW: 0.8, J.L_KNEE: 1.2})
    robot.step(1500)
    s = robot.get_state()
    assert robot.arm_weight == 1.0
    assert s.joints[J.R_SHOULDER_PITCH].position == pytest.approx(-1.5, abs=0.2)
    assert s.joints[J.HEAD_YAW].position == pytest.approx(0.8, abs=0.05)
    assert abs(s.joints[J.L_KNEE].position) < 0.05 and robot.skipped == {J.L_KNEE}
    robot.release(wait=False)
    robot.step(1500)
    assert robot.arm_weight == 0.0
    assert abs(robot.get_state().joints[J.R_SHOULDER_PITCH].position) < 0.1


def test_arm_control_ramps_in(walker):
    """Taking over the arms blends over a second instead of jumping."""
    robot, _, _ = walker
    robot.engage()
    robot.set_joints({J.R_SHOULDER_PITCH: -2.0})
    robot.step(100)   # 0.2 s
    assert 0.1 < robot.arm_weight < 0.3
    assert robot.get_state().joints[J.R_SHOULDER_PITCH].position > -1.0


def test_robot_moves_follow_the_real_rules(walker):
    robot, loco, arms = walker
    presets, recorded = arms.list()
    assert {RELEASE_ID, SHAKE_HAND_ID} <= {p["id"] for p in presets} and recorded == []
    with pytest.raises(RuntimeError, match=ERRORS[7402]):
        arms.run(12345)
    robot.engage()
    with pytest.raises(RuntimeError, match="busy"):
        arms.run(SHAKE_HAND_ID)
    robot.release(wait=False)
    robot._weight = 0.0
    loco.damp()
    with pytest.raises(RuntimeError, match="current state"):
        arms.run(SHAKE_HAND_ID)
    robot.set_fsm(FSM_STAND)


def test_handshake_holds_until_released(walker):
    robot, loco, arms = walker
    arms._arms.wait = lambda s: None
    robot.set_fsm(FSM_WALK)
    arms.run(SHAKE_HAND_ID)
    assert arms.holding == SHAKE_HAND_ID and robot.controller_arms[J.R_SHOULDER_PITCH] < -0.5
    with pytest.raises(RuntimeError, match="Release"):
        arms.run(901)
    arms.run(RELEASE_ID)
    assert arms.holding is None and robot.controller_arms == {}


def test_home_and_stop_leave_the_legs_to_the_controller(walker):
    """A gesture ending in home must not report (or try) moving the legs while walking."""
    robot, _, _ = walker
    robot.engage()
    robot.step(600)
    robot.set_joints({J.R_ELBOW: 1.0})
    robot.home(duration=0.05)
    robot.hold_current_pose()
    assert robot.skipped == set()


def test_robot_moves_dont_freeze_the_stepping_legs(walker):
    robot, loco, arms = walker
    arms._arms.wait = lambda s: None
    loco.start()
    arms._arms.home(duration=0.05)   # what the stand-in moves end with
    assert set(robot.controller_arms) <= set(J) and J.L_KNEE not in robot.controller_arms


def test_handshake_starts_by_offering_the_hand():
    """Unitree's clients send task 2 (offer) first, then 3 (withdraw)."""
    from r1.loco import Loco
    sent = []
    loco = Loco.__new__(Loco)
    loco._lock = __import__("threading").Lock()
    loco._c = type("C", (), {"SetTaskId": lambda self, t: sent.append(t) or 0})()
    loco.shake_hand(); loco.shake_hand(); loco.shake_hand()
    assert sent == [2, 3, 2]
