"""Physics tests on the official R1 model: PD tracking under gravity, pinned vs free base."""
import math

import pytest

from r1 import SIM_JOINTS, JointId


def test_holds_zero_pose_under_gravity(mj_robot):
    mj_robot.step(1000)   # 2 s
    s = mj_robot.get_state()
    for jid in SIM_JOINTS:
        assert abs(s.joints[jid].position) < math.radians(5), jid.name


@pytest.mark.parametrize("jid,target", [
    (JointId.R_SHOULDER_ROLL, -1.2), (JointId.L_SHOULDER_PITCH, -1.5), (JointId.R_ELBOW, 1.2),
    (JointId.WAIST_YAW, 0.6), (JointId.L_KNEE, 1.0), (JointId.HEAD_PITCH, 0.5), (JointId.HEAD_YAW, -1.5),
], ids=lambda v: getattr(v, "name", str(v)))
def test_pd_tracks_target(mj_robot, jid, target):
    mj_robot.set_joint(jid, target)
    mj_robot.step(1500)   # 3 s
    assert mj_robot.get_state().joints[jid].position == pytest.approx(target, abs=math.radians(6))


def test_torque_respects_motor_limit(mj_robot):
    mj_robot.set_joint(JointId.R_SHOULDER_PITCH, -3.0)   # big jump → saturates
    mj_robot.step(5)
    assert abs(mj_robot.get_state().joints[JointId.R_SHOULDER_PITCH].torque) <= 25.0 + 1e-9


def test_fixed_base_stays_put(mj_robot):
    mj_robot.set_joints({JointId.R_SHOULDER_PITCH: -2.9, JointId.L_KNEE: 1.5})
    mj_robot.step(1000)
    assert mj_robot.data.qpos[2] == pytest.approx(0.74)


def test_free_base_starts_on_its_feet_then_falls():
    """Without a balance controller the unpinned robot topples: documented in example 03."""
    from simulator.mujoco_robot import MujocoRobot
    r = MujocoRobot(viewer=False, fixed_base=False)
    r.step(250)   # 0.5 s: feet on the floor, still upright
    assert 0.6 < r.data.qpos[2] < 0.8
    r.step(1500)  # +3 s: lying on the floor
    assert r.data.qpos[2] < 0.3


def test_reset_restores_pose(mj_robot):
    mj_robot.set_joint(JointId.WAIST_YAW, 1.0)
    mj_robot.step(500)
    mj_robot.reset()
    assert mj_robot.get_state().joints[JointId.WAIST_YAW].position == 0.0
    assert mj_robot.targets()[JointId.WAIST_YAW].position == 0.0
