"""Robot API contract, on the lightweight SimRobot."""
import math
import time

import pytest

from r1 import JointId, RobotCommand, JointCommand, JOINT_SPECS, SimRobot, make_robot


def test_make_robot_modes():
    assert isinstance(make_robot("sim"), SimRobot)
    with pytest.raises(ValueError, match="Unknown mode"):
        make_robot("nope")


def test_context_manager():
    with make_robot("sim") as r:
        assert r.get_state().connected


def test_get_state_returns_copy(sim_robot):
    s = sim_robot.get_state()
    s.joints[JointId.WAIST_YAW].position = 99.0
    assert sim_robot.get_state().joints[JointId.WAIST_YAW].position != 99.0


def test_commanding_one_joint_keeps_other_targets(sim_robot):
    sim_robot.set_joint(JointId.R_ELBOW, 1.0)
    sim_robot.set_joint(JointId.L_ELBOW, -0.5)
    t = sim_robot.targets()
    assert t[JointId.R_ELBOW].position == 1.0
    assert t[JointId.L_ELBOW].position == -0.5


def test_default_gains_filled_in(sim_robot):
    sim_robot.set_joint(JointId.L_KNEE, 0.3)
    t = sim_robot.targets()[JointId.L_KNEE]
    assert (t.kp, t.kd) == (JOINT_SPECS[JointId.L_KNEE].kp, JOINT_SPECS[JointId.L_KNEE].kd)


def test_command_is_clamped(sim_robot):
    sim_robot.send_command(RobotCommand({JointId.WAIST_ROLL: JointCommand(position=5.0)}))
    assert sim_robot.targets()[JointId.WAIST_ROLL].position == JOINT_SPECS[JointId.WAIST_ROLL].upper


def test_joint_reaches_target(sim_robot):
    sim_robot.set_joint(JointId.WAIST_YAW, math.radians(30))
    time.sleep(1.0)
    assert sim_robot.get_state().joints[JointId.WAIST_YAW].position == pytest.approx(math.radians(30), abs=math.radians(3))


def test_move_to_pose_blocks_for_duration(sim_robot):
    t0 = time.perf_counter()
    sim_robot.move_to_pose({JointId.R_ELBOW: 1.0}, duration=0.5)
    assert 0.45 < time.perf_counter() - t0 < 0.8
    assert sim_robot.targets()[JointId.R_ELBOW].position == pytest.approx(1.0)


def test_non_numeric_targets_are_refused():
    """NaN used to come out of the limit check as the upper limit: a jump to the end stop."""
    robot = SimRobot()
    for bad in (math.nan, math.inf, -math.inf):
        with pytest.raises(ValueError):
            robot.set_joint(JointId.R_ELBOW, bad)
    assert JointId.R_ELBOW not in robot.targets()


def test_real_robot_reports_a_silent_link_as_disconnected():
    from r1 import RealRobot
    robot = RealRobot("lo", confirm=False)          # constructing doesn't touch the network
    robot._state.connected = True
    robot._last_state = time.monotonic()
    assert robot.get_state().connected
    robot._last_state = time.monotonic() - 1.0        # nothing for a second: cable out, robot off
    assert not robot.get_state().connected
