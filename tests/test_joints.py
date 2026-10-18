"""The joint table must agree with the official MuJoCo model and the SDK's motor layout."""
import mujoco
import pytest

from r1.joints import ALL_JOINTS, JOINT_SPECS, LOCKED_SLOTS, NUM_MOTOR_SLOTS, SIM_JOINTS, JointId, clamp_joint
from simulator.mujoco_robot import SCENE_XML


@pytest.fixture(scope="module")
def model():
    return mujoco.MjModel.from_xml_path(str(SCENE_XML))


def test_every_joint_has_a_spec():
    assert set(JOINT_SPECS) == set(JointId)


def test_slots_match_sdk_layout():
    # From unitree_sdk2_python/example/r1/low_level/r1_low_level_example.py (joint_idx_in_idl)
    sdk_slots = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13,
                 15, 16, 17, 18, 19, 22, 23, 24, 25, 26, 29, 30]
    assert sorted(j.value for j in ALL_JOINTS) == sdk_slots
    assert not set(LOCKED_SLOTS) & set(sdk_slots)
    assert max(sdk_slots) < NUM_MOTOR_SLOTS


def test_sim_joints_exist_in_model(model):
    for jid in SIM_JOINTS:
        name = JOINT_SPECS[jid].mjcf_name
        assert mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, name) >= 0, name


def test_actuator_index_equals_motor_slot(model):
    """MuJoCo actuator order mirrors the DDS motor slots, so sim and robot agree."""
    for jid in SIM_JOINTS:
        act = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_ACTUATOR, JOINT_SPECS[jid].mjcf_name.removesuffix("_joint"))
        assert act == jid.value, jid.name


@pytest.mark.parametrize("jid", SIM_JOINTS, ids=lambda j: j.name)
def test_limits_match_model(model, jid):
    spec = JOINT_SPECS[jid]
    j = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, spec.mjcf_name)
    lo, hi = model.jnt_range[j]
    assert spec.lower == pytest.approx(lo, abs=1e-3)
    assert spec.upper == pytest.approx(hi, abs=1e-3)


@pytest.mark.parametrize("jid", SIM_JOINTS, ids=lambda j: j.name)
def test_torque_limit_matches_model(model, jid):
    spec = JOINT_SPECS[jid]
    a = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_ACTUATOR, spec.mjcf_name.removesuffix("_joint"))
    assert spec.max_torque == pytest.approx(model.actuator_ctrlrange[a][1])


def test_zero_pose_within_limits():
    for jid, spec in JOINT_SPECS.items():
        assert spec.lower <= 0.0 <= spec.upper, jid.name


def test_clamp():
    spec = JOINT_SPECS[JointId.R_ELBOW]
    assert clamp_joint(JointId.R_ELBOW, 99) == spec.upper
    assert clamp_joint(JointId.R_ELBOW, -99) == spec.lower
    assert clamp_joint(JointId.R_ELBOW, 0.5) == 0.5
