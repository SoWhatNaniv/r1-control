"""Safety mode: speed cap, softer gains, no jump when it is switched off."""
import math

import pytest

from r1 import JOINT_SPECS, JointId, RealRobot

J = JointId.R_SHOULDER_ROLL


def test_off_by_default_in_sim_on_for_real(mj_robot):
    assert not mj_robot.safety.enabled
    assert RealRobot("lo", confirm=False).safety.enabled   # constructing doesn't connect


def test_speed_is_capped(mj_robot):
    mj_robot.set_safety(enabled=True, max_speed_deg=30)
    mj_robot.set_joint(J, -1.2)          # a 69° jump
    mj_robot.step(500)                   # 1 s
    pos = mj_robot.get_state().joints[J].position
    assert pos == pytest.approx(-math.radians(30), abs=math.radians(5))   # only ~30° in 1 s
    mj_robot.step(2000)                  # +4 s: gets there in the end
    assert mj_robot.get_state().joints[J].position == pytest.approx(-1.2, abs=math.radians(8))


def test_unlimited_without_safety(mj_robot):
    mj_robot.set_joint(J, -1.2)
    mj_robot.step(500)
    assert mj_robot.get_state().joints[J].position == pytest.approx(-1.2, abs=math.radians(6))


def test_gains_are_scaled(mj_robot):
    mj_robot.set_safety(enabled=True, gain_scale=0.3)
    out = mj_robot._apply_safety(mj_robot.targets(), lambda j: 0.0, 0.002)
    spec = JOINT_SPECS[J]
    assert out[J].kp == pytest.approx(spec.kp * 0.3)
    assert out[J].kd == pytest.approx(spec.kd)       # damping kept: softer but not bouncy


def test_turning_off_mid_motion_does_not_jump(mj_robot):
    mj_robot.set_safety(enabled=True, max_speed_deg=20)
    mj_robot.set_joint(J, -1.2)
    mj_robot.step(500)                   # halfway-ish
    before = mj_robot.get_state().joints[J].position
    mj_robot.set_safety(enabled=False)
    assert mj_robot.targets()[J].position == pytest.approx(before, abs=math.radians(3))


def test_limits_are_clamped(mj_robot):
    mj_robot.set_safety(max_speed_deg=10_000, gain_scale=5)
    assert math.degrees(mj_robot.safety.max_speed) == pytest.approx(360)
    assert mj_robot.safety.gain_scale == 1.0
