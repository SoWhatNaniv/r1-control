"""
High-level gestures built from joint targets.

Joint conventions (checked visually on the official MuJoCo model):
  shoulder pitch  negative = arm forward/up      (-2.9 ≈ straight up)
  shoulder roll   right negative / left positive = arm out to the side
  elbow           0 = forearm bent 90° forward, +1.57 = straight arm, negative = bent further up
  hip pitch       negative = thigh forward;  knee positive = bend
  waist yaw       positive = turn left
"""
from __future__ import annotations

import math

from r1.joints import JointId as J
from r1.robot import Robot


def _side(arm: str):
    """Joint ids and sign for the chosen arm. Left mirrors right with sign = -1 on roll/yaw."""
    if arm == "right":
        return J.R_SHOULDER_PITCH, J.R_SHOULDER_ROLL, J.R_SHOULDER_YAW, J.R_ELBOW, J.R_WRIST_ROLL, 1.0
    if arm == "left":
        return J.L_SHOULDER_PITCH, J.L_SHOULDER_ROLL, J.L_SHOULDER_YAW, J.L_ELBOW, J.L_WRIST_ROLL, -1.0
    raise ValueError("arm must be 'right' or 'left'")


class MotionController:
    def __init__(self, robot: Robot) -> None:
        self.robot = robot

    def home(self, duration: float = 1.5) -> None:
        self.robot.home(duration)

    # ---- Arms ----

    def wave(self, arm: str = "right", reps: int = 3) -> None:
        pitch, roll, yaw, elbow, wrist, s = _side(arm)
        self.robot.move_to_pose({pitch: -0.3, roll: -1.3 * s, yaw: -1.5 * s, elbow: -0.6}, duration=1.0)
        for _ in range(reps):
            self.robot.move_to_pose({elbow: -0.95, wrist: 0.4 * s}, duration=0.35)
            self.robot.move_to_pose({elbow: -0.15, wrist: -0.4 * s}, duration=0.35)
        self.robot.move_to_pose({pitch: 0.0, roll: 0.0, yaw: 0.0, elbow: 0.0, wrist: 0.0}, duration=1.0)

    def raise_arms(self, duration: float = 1.5) -> None:
        self.robot.move_to_pose({J.R_SHOULDER_PITCH: -2.9, J.L_SHOULDER_PITCH: -2.9,
                                 J.R_ELBOW: 1.5, J.L_ELBOW: 1.5}, duration=duration)

    def t_pose(self, duration: float = 1.5) -> None:
        self.robot.move_to_pose({J.R_SHOULDER_PITCH: 0.0, J.L_SHOULDER_PITCH: 0.0,
                                 J.R_SHOULDER_ROLL: -1.5, J.L_SHOULDER_ROLL: 1.5,
                                 J.R_ELBOW: 1.5, J.L_ELBOW: 1.5}, duration=duration)

    def flex(self, duration: float = 1.2) -> None:
        """Double-biceps pose."""
        self.robot.move_to_pose({J.R_SHOULDER_PITCH: -0.2, J.L_SHOULDER_PITCH: -0.2,
                                 J.R_SHOULDER_ROLL: -1.4, J.L_SHOULDER_ROLL: 1.4,
                                 J.R_SHOULDER_YAW: -1.5, J.L_SHOULDER_YAW: 1.5,
                                 J.R_ELBOW: -0.7, J.L_ELBOW: -0.7}, duration=duration)

    def clap(self, reps: int = 4) -> None:
        base = {J.R_SHOULDER_PITCH: -1.3, J.L_SHOULDER_PITCH: -1.3, J.R_ELBOW: 0.4, J.L_ELBOW: 0.4}
        open_ = {**base, J.R_SHOULDER_ROLL: -0.5, J.L_SHOULDER_ROLL: 0.5,
                 J.R_SHOULDER_YAW: 0.0, J.L_SHOULDER_YAW: 0.0}
        closed = {**base, J.R_SHOULDER_ROLL: 0.1, J.L_SHOULDER_ROLL: -0.1,
                  J.R_SHOULDER_YAW: 0.3, J.L_SHOULDER_YAW: -0.3}
        self.robot.move_to_pose(open_, duration=0.8)
        for _ in range(reps):
            self.robot.move_to_pose(closed, duration=0.25)
            self.robot.move_to_pose(open_, duration=0.25)
        self.home(1.0)

    def point(self, direction_deg: float, arm: str = "right") -> None:
        """Turn the waist toward `direction_deg` (positive = left) and point straight ahead."""
        pitch, roll, yaw, elbow, wrist, s = _side(arm)
        self.robot.move_to_pose({J.WAIST_YAW: math.radians(direction_deg), pitch: -1.5, elbow: 1.5},
                                duration=1.2)

    # ---- Waist & head ----

    def look_around(self, angle_deg: float = 45.0) -> None:
        a = math.radians(angle_deg)
        for target in (a, -a, 0.0):
            self.robot.move_to_pose({J.WAIST_YAW: target, J.HEAD_YAW: target * 0.5}, duration=1.2)

    def lean(self, angle_deg: float = 20.0) -> None:
        a = math.radians(angle_deg)
        for target in (a, -a, 0.0):
            self.robot.move_to_pose({J.WAIST_ROLL: target}, duration=0.9)

    def nod(self, reps: int = 2) -> None:
        """Head joints exist on the real robot only (not in the MuJoCo model)."""
        for _ in range(reps):
            self.robot.move_to_pose({J.HEAD_PITCH: 0.3}, duration=0.3)
            self.robot.move_to_pose({J.HEAD_PITCH: -0.1}, duration=0.3)
        self.robot.move_to_pose({J.HEAD_PITCH: 0.0}, duration=0.2)

    # ---- Legs (use with fixed_base=True in the sim or the robot on a gantry) ----

    def march(self, steps: int = 4) -> None:
        legs = [(J.R_HIP_PITCH, J.R_KNEE, J.R_ANKLE_PITCH, J.L_SHOULDER_PITCH, J.R_SHOULDER_PITCH),
                (J.L_HIP_PITCH, J.L_KNEE, J.L_ANKLE_PITCH, J.R_SHOULDER_PITCH, J.L_SHOULDER_PITCH)]
        for i in range(steps):
            hip, knee, ankle, arm_fwd, arm_back = legs[i % 2]
            self.robot.move_to_pose({hip: -1.2, knee: 1.8, ankle: -0.4, arm_fwd: -0.6, arm_back: 0.4},
                                    duration=0.45)
            self.robot.move_to_pose({hip: 0.0, knee: 0.0, ankle: 0.0, arm_fwd: 0.0, arm_back: 0.0},
                                    duration=0.45)

    # ---- Combos ----

    def dance(self, beats: int = 8) -> None:
        for i in range(beats):
            s = 1 if i % 2 == 0 else -1
            self.robot.move_to_pose({
                J.WAIST_YAW: 0.35 * s, J.WAIST_ROLL: 0.15 * s,
                J.R_SHOULDER_PITCH: -2.4 if s > 0 else -0.6, J.L_SHOULDER_PITCH: -0.6 if s > 0 else -2.4,
                J.R_SHOULDER_ROLL: -0.4, J.L_SHOULDER_ROLL: 0.4,
                J.R_ELBOW: 0.8, J.L_ELBOW: 0.8,
            }, duration=0.4)
        self.home(1.0)

    def demo(self) -> None:
        """Every gesture in sequence. Good first thing to watch in the simulator."""
        for name, fn in [("wave right", lambda: self.wave("right")),
                         ("wave left", lambda: self.wave("left")),
                         ("raise arms", self.raise_arms), ("t-pose", self.t_pose),
                         ("flex", self.flex), ("clap", self.clap),
                         ("look around", self.look_around), ("lean", self.lean),
                         ("march", self.march), ("dance", self.dance)]:
            print(f"  ▶ {name}")
            fn()
            self.robot.wait(0.3)
            if name in ("raise arms", "t-pose", "flex"):
                self.home(1.0)
