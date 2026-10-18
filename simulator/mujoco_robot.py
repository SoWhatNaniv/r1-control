"""
MuJoCo backend: the official Unitree R1 model with full rigid-body physics and a 3D viewer.

Motors are driven exactly like on the real robot: every 2 ms each joint gets
    tau = kp * (q_target - q) + kd * (dq_target - dq) + tau_ff
clipped to the motor's torque limit.

With fixed_base=True (default) the pelvis is pinned at standing height, like Unitree's
"elastic band", so the robot can't fall and you can try arm/leg motions safely. With
fixed_base=False it stands on the floor under gravity, and joint PD alone topples it within
a couple of seconds: a biped needs a balance controller.
"""
from __future__ import annotations

import copy
import threading
import time
from pathlib import Path

import mujoco
import numpy as np

from r1.joints import ALL_JOINTS, JOINT_SPECS, SIM_JOINTS, JointId
from r1.robot import Robot
from r1.state import IMUData, RobotState

SCENE_XML = Path(__file__).parent / "assets" / "r1" / "scene.xml"
LOCKED_JOINTS = ("waist_pitch_joint", "left_wrist_pitch_joint", "left_wrist_yaw_joint",
                 "right_wrist_pitch_joint", "right_wrist_yaw_joint")
STAND_HEIGHT = 0.74   # pelvis height in R1_C++.xml with legs straight
VIEWER_HZ = 60


class MujocoRobot(Robot):

    def __init__(self, viewer: bool = True, fixed_base: bool = True, realtime: bool = True,
                 scene: str | Path = SCENE_XML) -> None:
        super().__init__()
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
            # Head isn't in the model: report its target so code reading it still works
            for jid in set(ALL_JOINTS) - set(SIM_JOINTS):
                t = self._targets.get(jid)
                state.joints[jid].position = t.position if t else 0.0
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
        with self._targets_lock:
            self._targets.clear()
            self._limited.clear()
        self.set_joints({j: 0.0 for j in ALL_JOINTS})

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
            d.qpos[0:7] = [0, 0, STAND_HEIGHT, 1, 0, 0, 0]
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
