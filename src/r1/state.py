"""Robot state and command dataclasses."""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from r1.joints import JointId


@dataclass
class IMUData:
    accelerometer: tuple[float, float, float] = (0.0, 0.0, 9.81)  # m/s^2
    gyroscope: tuple[float, float, float] = (0.0, 0.0, 0.0)       # rad/s
    quaternion: tuple[float, float, float, float] = (1.0, 0.0, 0.0, 0.0)  # w,x,y,z
    rpy: tuple[float, float, float] = (0.0, 0.0, 0.0)             # rad


@dataclass
class JointState:
    position: float = 0.0     # rad
    velocity: float = 0.0     # rad/s
    torque: float = 0.0       # Nm
    temperature: float = 25.0  # °C


@dataclass
class RobotState:
    joints: dict[JointId, JointState] = field(default_factory=lambda: {j: JointState() for j in JointId})
    imu: IMUData = field(default_factory=IMUData)
    timestamp: float = field(default_factory=time.time)
    connected: bool = False
    # Pelvis pose in the world: (x, y, z, qw, qx, qy, qz). None = unknown (drawn standing upright).
    base_pose: tuple[float, ...] | None = None

    def positions(self) -> dict[JointId, float]:
        return {j: s.position for j, s in self.joints.items()}


@dataclass
class JointCommand:
    position: float
    velocity: float = 0.0
    torque: float = 0.0          # feed-forward Nm
    kp: float | None = None      # None = joint's default gain
    kd: float | None = None


@dataclass
class RobotCommand:
    """Targets for some joints. Joints left out keep their previous target."""
    joints: dict[JointId, JointCommand] = field(default_factory=dict)
