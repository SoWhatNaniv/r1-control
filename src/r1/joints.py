"""
R1 joint table.

Each JointId value IS the motor slot in the Unitree HG DDS LowCmd/LowState
messages, exactly as in unitree_sdk2_python/example/r1/low_level/r1_low_level_example.py.
Limits and torque caps come from the official MuJoCo model (unitree_mujoco/unitree_robots/r1);
default PD gains come from the same SDK example.

Slots 14, 20, 21, 27, 28 (waist pitch, wrist pitch/yaw) exist in the message but are not
actuated on the R1. The head (29, 30) is not in Unitree's MuJoCo model: we added it to our copy,
with the joint positions, limits and torques of unitree_ros/robots/r1_description/R1.urdf.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from enum import IntEnum


class JointId(IntEnum):
    # Left leg
    L_HIP_PITCH   = 0
    L_HIP_ROLL    = 1
    L_HIP_YAW     = 2
    L_KNEE        = 3
    L_ANKLE_PITCH = 4
    L_ANKLE_ROLL  = 5
    # Right leg
    R_HIP_PITCH   = 6
    R_HIP_ROLL    = 7
    R_HIP_YAW     = 8
    R_KNEE        = 9
    R_ANKLE_PITCH = 10
    R_ANKLE_ROLL  = 11
    # Waist
    WAIST_ROLL = 12
    WAIST_YAW  = 13
    # Left arm
    L_SHOULDER_PITCH = 15
    L_SHOULDER_ROLL  = 16
    L_SHOULDER_YAW   = 17
    L_ELBOW          = 18
    L_WRIST_ROLL     = 19
    # Right arm
    R_SHOULDER_PITCH = 22
    R_SHOULDER_ROLL  = 23
    R_SHOULDER_YAW   = 24
    R_ELBOW          = 25
    R_WRIST_ROLL     = 26
    # Head
    HEAD_PITCH = 29
    HEAD_YAW   = 30


NUM_MOTOR_SLOTS = 35          # size of motor_cmd[] in the HG LowCmd message
LOCKED_SLOTS = (14, 20, 21, 27, 28)


@dataclass(frozen=True)
class JointSpec:
    joint_id: JointId
    mjcf_name: str | None   # joint name in R1_C++.xml (None = not simulated in MuJoCo)
    lower: float            # rad
    upper: float            # rad
    max_torque: float       # Nm
    max_vel: float          # rad/s
    kp: float               # default position gain
    kd: float               # default damping gain


def _spec(jid, mjcf, lower, upper, torque, vel, kp, kd):
    return JointSpec(jid, mjcf, lower, upper, torque, vel, kp, kd)


J = JointId
JOINT_SPECS: dict[JointId, JointSpec] = {s.joint_id: s for s in [
    _spec(J.L_HIP_PITCH,   "left_hip_pitch_joint",   -2.9322, 2.5482,  88, 20, 200, 3),
    _spec(J.L_HIP_ROLL,    "left_hip_roll_joint",    -1.0472, 1.7453,  88, 20, 200, 3),
    _spec(J.L_HIP_YAW,     "left_hip_yaw_joint",     -2.7402, 2.7402,  88, 20, 200, 3),
    _spec(J.L_KNEE,        "left_knee_joint",        -0.1745, 2.4260, 139, 20, 200, 3),
    _spec(J.L_ANKLE_PITCH, "left_ankle_pitch_joint", -0.8727, 0.5760,  50, 20, 200, 3),
    _spec(J.L_ANKLE_ROLL,  "left_ankle_roll_joint",  -0.2618, 0.2618,  50, 20, 200, 3),
    _spec(J.R_HIP_PITCH,   "right_hip_pitch_joint",  -2.9322, 2.5482,  88, 20, 200, 3),
    _spec(J.R_HIP_ROLL,    "right_hip_roll_joint",   -1.7453, 1.0472,  88, 20, 200, 3),
    _spec(J.R_HIP_YAW,     "right_hip_yaw_joint",    -2.7402, 2.7402,  88, 20, 200, 3),
    _spec(J.R_KNEE,        "right_knee_joint",       -0.1745, 2.4260, 139, 20, 200, 3),
    _spec(J.R_ANKLE_PITCH, "right_ankle_pitch_joint",-0.8727, 0.5760,  50, 20, 200, 3),
    _spec(J.R_ANKLE_ROLL,  "right_ankle_roll_joint", -0.2618, 0.2618,  50, 20, 200, 3),
    _spec(J.WAIST_ROLL,    "waist_roll_joint",       -0.5236, 0.5236,  50, 15, 300, 5),
    _spec(J.WAIST_YAW,     "waist_yaw_joint",        -2.6180, 2.6180,  88, 15, 300, 5),
    _spec(J.L_SHOULDER_PITCH, "left_shoulder_pitch_joint",  -3.1416, 2.0944, 25, 20, 100, 2),
    _spec(J.L_SHOULDER_ROLL,  "left_shoulder_roll_joint",   -0.2269, 2.4784, 25, 20, 100, 2),
    _spec(J.L_SHOULDER_YAW,   "left_shoulder_yaw_joint",    -1.9199, 1.9199, 25, 20, 100, 2),
    _spec(J.L_ELBOW,          "left_elbow_joint",           -0.9756, 2.1852, 25, 20, 100, 2),
    _spec(J.L_WRIST_ROLL,     "left_wrist_roll_joint",      -1.9199, 1.9199, 25, 20,  50, 2),
    _spec(J.R_SHOULDER_PITCH, "right_shoulder_pitch_joint", -3.1416, 2.0944, 25, 20, 100, 2),
    _spec(J.R_SHOULDER_ROLL,  "right_shoulder_roll_joint",  -2.4785, 0.2268, 25, 20, 100, 2),
    _spec(J.R_SHOULDER_YAW,   "right_shoulder_yaw_joint",   -1.9199, 1.9199, 25, 20, 100, 2),
    _spec(J.R_ELBOW,          "right_elbow_joint",          -0.9756, 2.1852, 25, 20, 100, 2),
    _spec(J.R_WRIST_ROLL,     "right_wrist_roll_joint",     -1.9199, 1.9199, 25, 20,  50, 2),
    # Head: limits from unitree_ros R1.urdf, gains from the SDK low-level example
    _spec(J.HEAD_PITCH, "head_pitch_joint", -0.6283, 0.6283, 33,   20,  50, 2),
    _spec(J.HEAD_YAW,   "head_yaw_joint",   -2.0071, 2.0071, 0.86, 11,  10, 0.1),
]}

ALL_JOINTS: tuple[JointId, ...] = tuple(JointId)
SIM_JOINTS: tuple[JointId, ...] = tuple(j for j in JointId if JOINT_SPECS[j].mjcf_name)


def clamp_joint(joint_id: JointId, value: float) -> float:
    # NaN would slip through min/max and come out as the upper limit: a full-speed jump to the end stop
    if not math.isfinite(value):
        raise ValueError(f"{joint_id.name}: target must be a number, got {value}")
    spec = JOINT_SPECS[joint_id]
    return max(spec.lower, min(spec.upper, value))


def default_pose() -> dict[JointId, float]:
    """Zero posture: legs straight, arms hanging, as in Unitree's low-level example."""
    return {j: 0.0 for j in JointId}


# Upper-body joints the arm SDK (rt/arm_sdk) drives while Unitree's controller keeps the legs
# balancing and walking, with that example's gains (softer than full joint control).
# unitree_sdk2/include/unitree/dds_wrapper/robots/r1/r1_pub.h and
# unitree_sdk2/example/r1/high_level/r1_arm_sdk_dds_example.cpp
ARM_SDK_GAINS: dict[JointId, tuple[float, float]] = {
    J.L_SHOULDER_PITCH: (50, 2), J.L_SHOULDER_ROLL: (50, 2), J.L_SHOULDER_YAW: (40, 2),
    J.L_ELBOW: (40, 2), J.L_WRIST_ROLL: (30, 2),
    J.R_SHOULDER_PITCH: (50, 2), J.R_SHOULDER_ROLL: (50, 2), J.R_SHOULDER_YAW: (40, 2),
    J.R_ELBOW: (40, 2), J.R_WRIST_ROLL: (30, 2),
    J.WAIST_YAW: (50, 3),
    J.HEAD_PITCH: (15, 1), J.HEAD_YAW: (15, 1),
}
ARM_SDK_JOINTS: tuple[JointId, ...] = tuple(ARM_SDK_GAINS)
