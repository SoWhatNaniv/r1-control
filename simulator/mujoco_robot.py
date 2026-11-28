"""
MuJoCo backend: the official Unitree R1 model with full rigid-body physics and a 3D viewer.

Motors are driven exactly like on the real robot: every 2 ms each joint gets
    tau = kp * (q_target - q) + kd * (dq_target - dq) + tau_ff
clipped to the motor's torque limit.

With fixed_base=True (default) the pelvis is pinned at standing height, like Unitree's
"elastic band", so the robot can't fall and you can try arm/leg motions safely. With
fixed_base=False it stands on the floor under gravity, and joint PD alone topples it within
a couple of seconds: a biped needs a balance controller.

With walking=True a stand-in for Unitree's walking controller runs the legs: the pelvis stays
pinned upright but glides over the floor at the commanded speed while the legs step and the arms
swing. It is a rehearsal aid, not a physics simulation of walking. It uses the real controller's
state numbers (FSM_*), and our code drives only the upper body, blended in like the arm SDK on
the real robot (UpperBodyControl).
"""
from __future__ import annotations

import copy
import math
import threading
import time
from pathlib import Path

import mujoco
import numpy as np

from r1.joints import ALL_JOINTS, ARM_SDK_JOINTS, JOINT_SPECS, SIM_JOINTS, JointId
from r1.robot import Robot, UpperBodyControl
from r1.state import IMUData, JointCommand, RobotCommand, RobotState

SCENE_XML = Path(__file__).parent / "assets" / "r1" / "scene.xml"
LOCKED_JOINTS = ("waist_pitch_joint", "left_wrist_pitch_joint", "left_wrist_yaw_joint",
                 "right_wrist_pitch_joint", "right_wrist_yaw_joint")
STAND_HEIGHT = 0.74   # pelvis height in R1_C++.xml with legs straight
VIEWER_HZ = 60

# Unitree walking-controller states (LocoClient SetFsmId), mirrored by the stand-in
FSM_ZERO_TORQUE, FSM_DAMP, FSM_STAND, FSM_GET_UP, FSM_LIE_DOWN, FSM_WALK = 0, 1, 4, 701, 702, 811
LIMP_STATES = (FSM_ZERO_TORQUE, FSM_DAMP, FSM_LIE_DOWN)
STEP_HZ = 1.6   # steps per second per leg while walking


class MujocoRobot(UpperBodyControl, Robot):

    def __init__(self, viewer: bool = True, fixed_base: bool = True, realtime: bool = True,
                 scene: str | Path = SCENE_XML, walking: bool = False) -> None:
        super().__init__()
        self._init_upper_body()
        self.walking = walking
        if walking:
            fixed_base = True   # the stand-in can't balance: it carries the pelvis
        self.fsm = FSM_STAND
        self._walk_cmd = (0.0, 0.0, 0.0)
        self._walk_until = 0.0              # sim time the current walk command runs out
        self._base = [0.0, 0.0, 0.0]        # x, y, heading of the gliding pelvis
        self._gait_phase = 0.0
        self._gait_amp = 0.0
        self._gait_dir = 1.0
        self.controller_arms: dict[JointId, float] = {}   # arm pose the stand-in plays (pretend arm actions)
        self.model = mujoco.MjModel.from_xml_path(str(scene))
        self.data = mujoco.MjData(self.model)
        self._use_viewer = viewer
        self._fixed_base = fixed_base
        self._realtime = realtime
        self._viewer = None
        self._viewer_thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._running = False
        self._thread: threading.Thread | None = None
        self.sim_time = 0.0

        m = self.model
        self._qadr, self._dadr, self._act = {}, {}, {}
        for jid in SIM_JOINTS:
            name = JOINT_SPECS[jid].mjcf_name
            j = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, name)
            if j < 0:
                raise RuntimeError(f"Joint '{name}' not found in {scene}")
            self._qadr[jid] = m.jnt_qposadr[j]
            self._dadr[jid] = m.jnt_dofadr[j]
            self._act[jid] = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_ACTUATOR, name.removesuffix("_joint"))
        self._locked = [(m.jnt_qposadr[j], m.jnt_dofadr[j])
                        for j in (mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, n) for n in LOCKED_JOINTS)]
        self._pelvis = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, "pelvis")

        self.reset()

    # ---- Robot API ----

    def connect(self) -> None:
        if self._use_viewer:
            import mujoco.viewer
            before = set(threading.enumerate())
            self._viewer = mujoco.viewer.launch_passive(self.model, self.data,
                                                        show_left_ui=False, show_right_ui=False)
            # launch_passive renders on its own thread but doesn't expose it. Keep it so
            # disconnect() can wait for it: exiting while it draws crashes inside GLFW.
            self._viewer_thread = next(iter(set(threading.enumerate()) - before), None)
            cam = self._viewer.cam
            cam.type = mujoco.mjtCamera.mjCAMERA_TRACKING
            cam.trackbodyid = self._pelvis
            cam.distance, cam.azimuth, cam.elevation = 2.6, 150, -12
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def disconnect(self) -> None:
        self._running = False
        if self._thread:
            self._thread.join(timeout=2.0)
        if self._viewer:
            self._viewer.close()
            if self._viewer_thread:
                self._viewer_thread.join(timeout=5.0)
            self._viewer = None

    def get_state(self) -> RobotState:
        with self._lock:
            d = self.data
            state = RobotState(connected=self._running, timestamp=time.time())
            for jid in SIM_JOINTS:
                js = state.joints[jid]
                js.position = float(d.qpos[self._qadr[jid]])
                js.velocity = float(d.qvel[self._dadr[jid]])
                js.torque = float(d.ctrl[self._act[jid]])
            state.base_pose = tuple(float(v) for v in d.qpos[0:7])
            w, x, y, z = (float(v) for v in d.qpos[3:7])
            state.imu = IMUData(
                accelerometer=tuple(float(v) for v in d.qacc[0:3] + np.array([0.0, 0.0, 9.81])),
                gyroscope=tuple(float(v) for v in d.qvel[3:6]),
                quaternion=(w, x, y, z),
                rpy=_quat_to_rpy(w, x, y, z),
            )
            return state

    # ---- Simulator extras ----

    def reset(self) -> None:
        """Put the robot back in the standing zero pose."""
        with self._lock:
            mujoco.mj_resetData(self.model, self.data)
            self.data.qpos[0:7] = [0, 0, STAND_HEIGHT, 1, 0, 0, 0]
            mujoco.mj_forward(self.model, self.data)
            self.sim_time = 0.0
            self._base = [0.0, 0.0, 0.0]
            self._walk_cmd, self._walk_until = (0.0, 0.0, 0.0), 0.0
            self._gait_amp = 0.0
            self.fsm = FSM_STAND
            self._weight = self._weight_goal = 0.0
            self.controller_arms = {}
        with self._targets_lock:
            self._targets.clear()
            self._limited.clear()
        if not self.walking:
            self.set_joints({j: 0.0 for j in ALL_JOINTS})

    def send_command(self, cmd: RobotCommand) -> None:
        super().send_command(self._upper_body_command(cmd) if self.walking else cmd)

    def controllable_joints(self) -> tuple[JointId, ...]:
        return ARM_SDK_JOINTS if self.walking else ALL_JOINTS

    # ---- Walking stand-in (walking=True) ----

    def set_walk_velocity(self, vx: float, vy: float, wz: float, duration: float = 1.0) -> None:
        """Walk at this speed (m/s, m/s, rad/s) for `duration` seconds, like LocoClient.SetVelocity."""
        self._walk_cmd = (float(vx), float(vy), float(wz))
        self._walk_until = self.sim_time + duration

    def set_fsm(self, fsm_id: int) -> None:
        self.fsm = int(fsm_id)
        if self.fsm != FSM_WALK:
            self._walk_until = 0.0

    def _walking_controller(self, user: dict[JointId, JointCommand], dt: float) -> dict[JointId, JointCommand]:
        """Targets for every joint: the stand-in's own (legs, arm swing) with ours blended into the upper body."""
        weight = self._ramp_weight(dt)
        moving = self.fsm == FSM_WALK and self.sim_time < self._walk_until
        vx, vy, wz = self._walk_cmd if moving else (0.0, 0.0, 0.0)
        x, y, heading = self._base
        self._base = [x + (vx * math.cos(heading) - vy * math.sin(heading)) * dt,
                      y + (vx * math.sin(heading) + vy * math.cos(heading)) * dt,
                      heading + wz * dt]

        # Step size follows the speed and fades in and out smoothly
        goal = min(1.0, max(abs(vx) / 0.4, abs(vy) / 0.25, abs(wz) / 0.8)) if moving else 0.0
        self._gait_amp += (goal - self._gait_amp) * min(1.0, 4 * dt)
        if abs(vx) > 0.02:
            self._gait_dir = 1.0 if vx > 0 else -1.0
        if self._gait_amp > 0.005:
            self._gait_phase = (self._gait_phase + 2 * math.pi * STEP_HZ * dt) % (2 * math.pi)
        a, s, d = self._gait_amp, math.sin(self._gait_phase), self._gait_dir
        lift_l, lift_r = max(0.0, s), max(0.0, -s)
        J = JointId
        pose = {j: 0.0 for j in ALL_JOINTS}
        pose.update({
            J.L_HIP_PITCH: -0.25 * a * s * d - 0.45 * a * lift_l, J.L_KNEE: 0.9 * a * lift_l,
            J.L_ANKLE_PITCH: -0.45 * a * lift_l,
            J.R_HIP_PITCH: 0.25 * a * s * d - 0.45 * a * lift_r, J.R_KNEE: 0.9 * a * lift_r,
            J.R_ANKLE_PITCH: -0.45 * a * lift_r,
            J.L_SHOULDER_PITCH: 0.3 * a * s * d, J.R_SHOULDER_PITCH: -0.3 * a * s * d,
        })
        pose.update(self.controller_arms)

        limp = self.fsm in LIMP_STATES
        out = {}
        for jid, q in pose.items():
            spec = JOINT_SPECS[jid]
            kp, kd = (0.0, 0.0 if self.fsm == FSM_ZERO_TORQUE else spec.kd) if limp else (spec.kp, spec.kd)
            t = user.get(jid)
            if t is not None and weight > 0 and jid in ARM_SDK_JOINTS:
                q, kp, kd = (weight * t.position + (1 - weight) * q, weight * t.kp + (1 - weight) * kp,
                             weight * t.kd + (1 - weight) * kd)
            out[jid] = JointCommand(q, 0.0, 0.0, kp, kd)
        return out

    def viewer_open(self) -> bool:
        return self._viewer is not None and self._viewer.is_running()

    def wait_for_viewer_close(self) -> None:
        """Block until the user closes the 3D window (returns at once when headless)."""
        while self.viewer_open():
            time.sleep(0.1)

    def step(self, n: int = 1) -> None:
        """Advance physics n steps synchronously. For headless use without connect()."""
        for _ in range(n):
            self._physics_step(self.targets())

    # ---- Internals ----

    def _physics_step(self, targets) -> None:
        m, d = self.model, self.data
        targets = self._apply_safety(targets, lambda j: float(d.qpos[self._qadr[j]]) if j in self._qadr
                                     else (self._targets[j].position if j in self._targets else 0.0), m.opt.timestep)
        if self.walking:
            targets = self._walking_controller(targets, m.opt.timestep)
        for jid, t in targets.items():
            a = self._act.get(jid)
            if a is None:
                continue
            q, dq = d.qpos[self._qadr[jid]], d.qvel[self._dadr[jid]]
            tau = t.kp * (t.position - q) + t.kd * (t.velocity - dq) + t.torque
            limit = JOINT_SPECS[jid].max_torque
            d.ctrl[a] = min(limit, max(-limit, tau))
        mujoco.mj_step(m, d)
        for qa, da in self._locked:
            d.qpos[qa] = 0.0
            d.qvel[da] = 0.0
        if self._fixed_base:
            x, y, heading = self._base
            d.qpos[0:7] = [x, y, STAND_HEIGHT, math.cos(heading / 2), 0, 0, math.sin(heading / 2)]
            d.qvel[0:6] = 0.0
        self.sim_time += m.opt.timestep

    def _loop(self) -> None:
        wall0, sim0 = time.perf_counter(), self.sim_time
        next_sync = 0.0
        while self._running:
            targets = self.targets()
            if self._viewer:
                with self._viewer.lock():
                    with self._lock:
                        self._physics_step(targets)
            else:
                with self._lock:
                    self._physics_step(targets)

            now = time.perf_counter()
            if self._viewer and now >= next_sync:
                if self._viewer.is_running():
                    self._viewer.sync()
                next_sync = now + 1.0 / VIEWER_HZ
            if self._realtime:
                ahead = (self.sim_time - sim0) - (now - wall0)
                if ahead > 0:
                    time.sleep(ahead)
                elif ahead < -0.25:   # fell behind (e.g. slow machine): don't try to catch up
                    wall0, sim0 = now, self.sim_time


def _quat_to_rpy(w: float, x: float, y: float, z: float) -> tuple[float, float, float]:
    roll = np.arctan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y))
    pitch = np.arcsin(np.clip(2 * (w * y - z * x), -1.0, 1.0))
    yaw = np.arctan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))
    return float(roll), float(pitch), float(yaw)
