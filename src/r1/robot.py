"""
Robot interface and backends.

    make_robot("mujoco")  official R1 model in the MuJoCo physics simulator, with a 3D window
    make_robot("sim")     lightweight headless simulator (no physics, used by fast unit tests)
    make_robot("real")    the physical robot over Ethernet via unitree_sdk2_python

All three share the same API, so code written against the simulator runs on the robot.
"""
from __future__ import annotations

import copy
import math
import os
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable

from r1.joints import ALL_JOINTS, JOINT_SPECS, NUM_MOTOR_SLOTS, JointId, clamp_joint, default_pose
from r1.state import IMUData, JointCommand, RobotCommand, RobotState


class MotionCancelled(Exception):
    """Raised inside a running motion when cancel_motion() is called (e.g. the STOP button)."""


@dataclass
class SafetyLimits:
    """
    "First time on hardware" mode, applied in every backend's control loop:
      - no joint target moves faster than max_speed, so a gesture or a slider jump plays slowly
      - motor stiffness (kp) is scaled by gain_scale, so the robot yields when it hits something
      - velocity and torque feed-forward are dropped
    On by default for the real robot.
    """
    enabled: bool = False
    max_speed: float = math.radians(30)   # rad/s
    gain_scale: float = 0.5

    def to_json(self) -> dict:
        return {"enabled": self.enabled, "max_speed_deg": round(math.degrees(self.max_speed), 1),
                "gain_scale": self.gain_scale}


class Robot(ABC):
    """Common API. Each backend runs its own control loop that tracks `self._targets`."""

    def __init__(self) -> None:
        self._targets: dict[JointId, JointCommand] = {}
        self._targets_lock = threading.Lock()
        self._cancel = threading.Event()
        self.safety = SafetyLimits()
        self._limited: dict[JointId, float] = {}   # rate-limited positions actually sent

    # ---- Safety mode ----

    def set_safety(self, enabled: bool | None = None, max_speed_deg: float | None = None,
                   gain_scale: float | None = None) -> None:
        with self._targets_lock:
            if max_speed_deg is not None:
                self.safety.max_speed = math.radians(max(1.0, min(360.0, float(max_speed_deg))))
            if gain_scale is not None:
                self.safety.gain_scale = max(0.05, min(1.0, float(gain_scale)))
            if enabled is not None and enabled != self.safety.enabled:
                if not enabled:
                    # Stay where the slowed-down motion currently is instead of jumping to the target
                    for jid, pos in self._limited.items():
                        if jid in self._targets:
                            self._targets[jid].position = pos
                self._limited.clear()
                self.safety.enabled = bool(enabled)

    def _apply_safety(self, targets: dict[JointId, JointCommand], measured: Callable[[JointId], float],
                      dt: float) -> dict[JointId, JointCommand]:
        """Called by each backend's control loop with the raw targets, every control step."""
        if not self.safety.enabled:
            return targets
        step = self.safety.max_speed * dt
        out = {}
        with self._targets_lock:
            for jid, t in targets.items():
                cur = self._limited.get(jid)
                if cur is None:
                    cur = measured(jid)   # start from where the joint really is
                cur += max(-step, min(step, t.position - cur))
                self._limited[jid] = cur
                out[jid] = JointCommand(cur, 0.0, 0.0, t.kp * self.safety.gain_scale, t.kd)
        return out

    # ---- Cancellation ----

    def cancel_motion(self) -> None:
        """Make any running move_to_pose()/wait() raise MotionCancelled until clear_cancel()."""
        self._cancel.set()

    def clear_cancel(self) -> None:
        self._cancel.clear()

    def wait(self, seconds: float) -> None:
        """Sleep that STOP can interrupt. Use this instead of time.sleep() inside gestures."""
        if self._cancel.wait(seconds):
            raise MotionCancelled()

    def hold_current_pose(self) -> None:
        """Freeze every target at the measured position (what STOP does after cancelling)."""
        self.set_joints(self.get_state().positions())

    @abstractmethod
    def connect(self) -> None: ...

    @abstractmethod
    def disconnect(self) -> None: ...

    @abstractmethod
    def get_state(self) -> RobotState: ...

    # ---- Commands ----

    def send_command(self, cmd: RobotCommand) -> None:
        """Update targets for the joints in `cmd`. Other joints keep their previous target."""
        with self._targets_lock:
            for jid, jc in cmd.joints.items():
                spec = JOINT_SPECS[jid]
                self._targets[jid] = JointCommand(
                    position=clamp_joint(jid, jc.position),
                    velocity=jc.velocity,
                    torque=jc.torque,
                    kp=spec.kp if jc.kp is None else jc.kp,
                    kd=spec.kd if jc.kd is None else jc.kd,
                )

    def targets(self) -> dict[JointId, JointCommand]:
        with self._targets_lock:
            return dict(self._targets)

    def set_joint(self, joint_id: JointId, position: float, kp: float | None = None,
                  kd: float | None = None) -> None:
        self.send_command(RobotCommand({joint_id: JointCommand(position, kp=kp, kd=kd)}))

    def set_joints(self, positions: dict[JointId, float], kp: float | None = None,
                   kd: float | None = None) -> None:
        self.send_command(RobotCommand({j: JointCommand(p, kp=kp, kd=kd) for j, p in positions.items()}))

    def move_to_pose(self, positions: dict[JointId, float], duration: float = 1.0,
                     rate_hz: float = 100.0) -> None:
        """Smoothly move the given joints to `positions` (rad) over `duration` seconds. Blocks."""
        current = self.targets()
        measured = self.get_state().joints
        start = {j: current[j].position if j in current else measured[j].position for j in positions}
        end = {j: clamp_joint(j, p) for j, p in positions.items()}
        steps = max(1, int(duration * rate_hz))
        t0 = time.perf_counter()
        for i in range(1, steps + 1):
            if self._cancel.is_set():
                raise MotionCancelled()
            # Cosine easing: zero velocity at both ends, gentle on the motors
            a = 0.5 - 0.5 * math.cos(math.pi * i / steps)
            self.set_joints({j: start[j] + a * (end[j] - start[j]) for j in positions})
            sleep = t0 + i / rate_hz - time.perf_counter()
            if sleep > 0 and self._cancel.wait(sleep):
                raise MotionCancelled()

    def home(self, duration: float = 2.0) -> None:
        self.move_to_pose(default_pose(), duration=duration)

    def __enter__(self) -> "Robot":
        self.connect()
        return self

    def __exit__(self, *_) -> None:
        self.disconnect()


class SimRobot(Robot):
    """
    Lightweight headless simulator: every joint follows its target as a critically damped
    second-order system. No gravity, contacts or 3D view. Use "mujoco" for the real thing.
    """

    CONTROL_HZ = 200
    OMEGA_N = 8.0    # natural frequency → ~0.5 s settling
    MAX_ACC = 25.0   # rad/s²

    def __init__(self) -> None:
        super().__init__()
        self._state = RobotState()
        self._lock = threading.Lock()
        self._running = False
        self._thread: threading.Thread | None = None
        self._state_callbacks: list[Callable[[RobotState], None]] = []

    def connect(self) -> None:
        self._state.connected = True
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def disconnect(self) -> None:
        self._running = False
        if self._thread:
            self._thread.join(timeout=1.0)
        self._state.connected = False

    def get_state(self) -> RobotState:
        with self._lock:
            return copy.deepcopy(self._state)

    def on_state(self, callback: Callable[[RobotState], None]) -> None:
        self._state_callbacks.append(callback)

    def _loop(self) -> None:
        dt = 1.0 / self.CONTROL_HZ
        while self._running:
            t0 = time.perf_counter()
            targets = self._apply_safety(self.targets(), lambda j: self._state.joints[j].position, dt)
            with self._lock:
                for jid, cmd in targets.items():
                    self._step_joint(jid, cmd, dt)
                self._state.timestamp = time.time()
                for cb in self._state_callbacks:
                    cb(self._state)
            sleep = dt - (time.perf_counter() - t0)
            if sleep > 0:
                time.sleep(sleep)

    def _step_joint(self, jid: JointId, cmd: JointCommand, dt: float) -> None:
        js = self._state.joints[jid]
        spec = JOINT_SPECS[jid]
        a = self.OMEGA_N ** 2 * (cmd.position - js.position) - 2.0 * self.OMEGA_N * js.velocity
        a = max(-self.MAX_ACC, min(self.MAX_ACC, a))
        js.velocity = max(-spec.max_vel, min(spec.max_vel, js.velocity + a * dt))
        js.position = clamp_joint(jid, js.position + js.velocity * dt)
        js.torque = a / self.MAX_ACC * spec.max_torque


class RealRobot(Robot):
    """
    Physical R1 via unitree_sdk2_python low-level control (rt/lowcmd at 500 Hz),
    following unitree_sdk2_python/example/r1/low_level/r1_low_level_example.py.

    With control=True, connect() RELEASES Unitree's built-in balance controller. From that
    moment your code owns every motor and the robot cannot balance by itself. Hang it on a
    gantry or support it before connecting.

    With control=False it only listens to rt/lowstate (safe alongside Unitree's own walking
    controller) and refuses commands.
    """

    CONTROL_DT = 0.002
    STALE_AFTER = 0.5   # s without rt/lowstate → reported as not connected (cable out, robot off)

    def __init__(self, interface: str = "eth0", confirm: bool = True, control: bool = True,
                 release_mode: bool | None = None, safety: bool = True) -> None:
        super().__init__()
        self.safety.enabled = safety   # slow & soft until you turn it off
        self._interface = interface
        self._confirm = confirm
        self._control = control
        # Ask Unitree's motion switcher to release its controller first. Off only for
        # tools/fake_robot.py, which doesn't run that service (R1_FAKE_ROBOT=1 does the same).
        self._release_mode = (os.environ.get("R1_FAKE_ROBOT") != "1") if release_mode is None else release_mode
        self._state = RobotState()
        self._lock = threading.Lock()
        self._mode_machine: int | None = None
        self._sub = None
        self._running = False
        self._thread: threading.Thread | None = None
        self._last_state = 0.0          # monotonic time of the last rt/lowstate
        self.loop_error: str | None = None   # last control-loop failure, for the UI

    def connect(self) -> None:
        try:
            from unitree_sdk2py.comm.motion_switcher.motion_switcher_client import MotionSwitcherClient
            from unitree_sdk2py.core.channel import ChannelPublisher, ChannelSubscriber
            from unitree_sdk2py.idl.default import unitree_hg_msg_dds__LowCmd_
            from unitree_sdk2py.idl.unitree_hg.msg.dds_ import LowCmd_, LowState_
            from unitree_sdk2py.utils.crc import CRC
        except ImportError as e:
            raise RuntimeError("unitree_sdk2_python is not installed. Run: make install-robot") from e
        from r1.dds import init_dds

        if self._control and self._confirm:
            print("WARNING: low-level control disables the R1's own balance controller.")
            print("Make sure the robot is hung up or supported and nothing is near it.")
            if input("Type 'yes' to continue: ").strip().lower() != "yes":
                raise RuntimeError("Aborted by user")

        init_dds(self._interface)

        self._sub = ChannelSubscriber("rt/lowstate", LowState_)
        self._sub.Init(self._on_low_state, 10)
        deadline = time.time() + 5.0
        while self._mode_machine is None:
            if time.time() > deadline:
                raise RuntimeError(f"No rt/lowstate received on '{self._interface}'. Check the cable and IP.")
            time.sleep(0.05)

        if not self._control:
            print(f"[RealRobot] Listening (read-only) on '{self._interface}'")
            return

        if self._release_mode:
            msc = MotionSwitcherClient()
            msc.SetTimeout(5.0)
            msc.Init()
            for _ in range(10):
                code, result = msc.CheckMode()
                if code != 0 or result is None:
                    raise RuntimeError(f"The robot's motion switcher didn't answer (code {code}). "
                                       "Is the robot fully booted?")
                if not result.get("name"):
                    break
                msc.ReleaseMode()
                time.sleep(1)
            else:
                raise RuntimeError("Unitree's controller didn't release the motors after 10 tries")

        self._crc = CRC()
        self._low_cmd = unitree_hg_msg_dds__LowCmd_()
        self._pub = ChannelPublisher("rt/lowcmd", LowCmd_)
        self._pub.Init()

        # Start by holding the pose the robot is in right now, so nothing jumps
        self.set_joints(self.get_state().positions())

        self._running = True
        self._thread = threading.Thread(target=self._control_loop, daemon=True)
        self._thread.start()
        print(f"[RealRobot] Connected on '{self._interface}'")

    def send_command(self, cmd: RobotCommand) -> None:
        if not self._control:
            raise RuntimeError("RealRobot is read-only (control=False)")
        super().send_command(cmd)

    def disconnect(self) -> None:
        try:
            self._disconnect_control()
        finally:
            if self._sub is not None:   # stop listening too, or a later connect adds a second subscriber
                self._sub.Close()
                self._sub = None
            self._state.connected = False

    def _disconnect_control(self) -> None:
        if not self._running:
            return
        # Damping mode: zero stiffness, keep damping so the joints slow down instead of dropping
        with self._targets_lock:
            for jid, cmd in self._targets.items():
                cmd.kp = 0.0
                cmd.velocity = 0.0
                cmd.torque = 0.0
        time.sleep(0.5)
        self._running = False
        if self._thread:
            self._thread.join(timeout=1.0)
        print("[RealRobot] Disconnected (motors left in damping)")

    def get_state(self) -> RobotState:
        with self._lock:
            state = copy.deepcopy(self._state)
        state.connected = state.connected and time.monotonic() - self._last_state < self.STALE_AFTER
        return state

    def _on_low_state(self, msg) -> None:
        with self._lock:
            for jid in ALL_JOINTS:
                ms = msg.motor_state[jid]
                js = self._state.joints[jid]
                js.position, js.velocity, js.torque = ms.q, ms.dq, ms.tau_est
                js.temperature = float(max(ms.temperature))   # two sensors per motor: trust the hotter
            imu = msg.imu_state
            self._state.imu = IMUData(tuple(imu.accelerometer), tuple(imu.gyroscope),
                                      tuple(imu.quaternion), tuple(imu.rpy))
            # No position estimate on the robot: draw it at standing height, tilted like the IMU
            self._state.base_pose = (0.0, 0.0, 0.74, *imu.quaternion)
            self._state.timestamp = time.time()
            self._state.connected = True
            self._last_state = time.monotonic()
            self._mode_machine = msg.mode_machine

    def _control_loop(self) -> None:
        next_t = time.perf_counter()
        while self._running:
            try:
                self._send_once()
                self.loop_error = None
            except Exception as e:   # keep going: a dead loop would leave the motors on a stale command
                if self.loop_error is None:
                    print(f"[RealRobot] control loop error: {type(e).__name__}: {e}")
                self.loop_error = f"{type(e).__name__}: {e}"
            next_t += self.CONTROL_DT
            now = time.perf_counter()
            if now - next_t > 0.05:   # fell far behind (busy PC): resume the beat, don't burst to catch up
                next_t = now
            time.sleep(max(0.0, next_t - now))

    def _send_once(self) -> None:
        targets = self._apply_safety(self.targets(), lambda j: self._state.joints[j].position, self.CONTROL_DT)
        cmd = self._low_cmd
        cmd.mode_pr = 0  # PR: ankles commanded as pitch/roll
        cmd.mode_machine = self._mode_machine
        for jid, t in targets.items():
            mc = cmd.motor_cmd[jid]
            mc.mode = 1
            mc.q, mc.dq, mc.tau, mc.kp, mc.kd = t.position, t.velocity, t.torque, t.kp, t.kd
        cmd.crc = self._crc.Crc(cmd)
        self._pub.Write(cmd)


assert max(ALL_JOINTS) < NUM_MOTOR_SLOTS


def make_robot(mode: str = "mujoco", interface: str = "eth0", **kwargs) -> Robot:
    """mode: 'mujoco' (3D physics sim), 'sim' (lightweight headless) or 'real' (hardware)."""
    if mode == "mujoco":
        from simulator.mujoco_robot import MujocoRobot
        return MujocoRobot(**kwargs)
    if mode == "sim":
        return SimRobot()
    if mode == "real":
        return RealRobot(interface=interface, **kwargs)
    raise ValueError(f"Unknown mode '{mode}'. Use 'mujoco', 'sim' or 'real'.")
