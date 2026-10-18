"""
RobotSession: the one place that owns the robot. Every browser talks to it.

Backends:
  sim        official R1 model in MuJoCo (headless, the browser draws it)
  real       physical robot, low-level joint control (Unitree's balance controller is OFF)
  real_walk  physical robot under Unitree's walking controller; we only read its state
             and send walking/high-level commands through LocoClient

One motion runs at a time. stop() cancels it and freezes every joint where it is.
"""
from __future__ import annotations

import collections
import math
import threading
import time
import traceback
from typing import Callable

from r1.gestures import GestureRegistry, run_keyframes
from r1.joints import JOINT_SPECS, JointId, clamp_joint
from r1.robot import MotionCancelled, RealRobot, Robot

BACKENDS = {
    "sim": "Simulator",
    "real": "Real robot: joint control",
    "real_walk": "Real robot: walking",
}

# Motor temperature limits (°C). Cautious guesses until Unitree gives the R1's real ones.
WARM_C = 65.0   # warn: give it a break soon
HOT_C = 80.0    # new motions are refused until it cools down
COOLED_C = WARM_C - 5   # back to normal only below this, so a motor at the line doesn't flood the log


class SessionError(Exception):
    """Something the user did that we refuse, with a message to show in the UI."""


class RobotSession:
    def __init__(self, registry: GestureRegistry, desktop_viewer: bool = False, fake_robot: bool = False) -> None:
        self.registry = registry
        self._desktop_viewer = desktop_viewer
        self._fake_robot = fake_robot   # tools/fake_robot.py: skip Unitree's motion-switcher handshake
        self.safety = {"enabled": False, "max_speed_deg": 30.0, "gain_scale": 0.5}
        self._lock = threading.RLock()
        self.robot: Robot | None = None
        self.loco = None
        self.backend = ""
        self.interface = "eth0"
        self.fixed_base = True
        self.busy: str | None = None
        self.busy_id: str | None = None   # gesture id, so two gestures with one name stay distinct
        self._motion_thread: threading.Thread | None = None
        self._logs: collections.deque = collections.deque(maxlen=200)
        self._log_seq = 0
        self._log_lock = threading.Lock()   # separate, so logging never waits on a backend switch
        # Walking: the newest (vx, vy, wz, when) waits here for the sender thread. A slow robot
        # answer then drops stale moves instead of queueing them up behind it.
        self._loco_cmd: tuple[float, float, float, float] | None = None
        self._loco_wake = threading.Event()
        self._loco_err_at = 0.0
        self._heat_seen: dict[str, str] = {}   # joint → "warm"/"hot" already logged
        threading.Thread(target=self._loco_sender, daemon=True, name="loco-sender").start()
        self.switch_backend("sim")

    # ---- Logging (shown in the UI) ----

    def log(self, msg: str, level: str = "info") -> None:
        with self._log_lock:
            self._log_seq += 1
            self._logs.append({"seq": self._log_seq, "t": time.time(), "level": level, "msg": msg})

    def logs_since(self, seq: int) -> list[dict]:
        with self._log_lock:
            return [e for e in self._logs if e["seq"] > seq]

    # ---- Backends ----

    def switch_backend(self, kind: str, interface: str = "eth0", fixed_base: bool | None = None,
                       confirmed: bool = False) -> None:
        if kind not in BACKENDS:
            raise SessionError(f"Unknown backend '{kind}'")
        if kind == "real" and not confirmed:
            raise SessionError("Confirm that the robot is hung up or supported before joint control")
        self.stop()   # outside the lock: the motion thread needs it to finish
        with self._lock:
            self._shutdown()
            if fixed_base is not None:
                self.fixed_base = fixed_base
            try:
                if kind == "sim":
                    from simulator.mujoco_robot import MujocoRobot
                    robot = MujocoRobot(viewer=self._desktop_viewer, fixed_base=self.fixed_base)
                elif kind == "real":
                    robot = RealRobot(interface, confirm=False, control=True, release_mode=not self._fake_robot)
                    if not self.safety["enabled"]:
                        self.safety["enabled"] = True   # every new hardware connection starts safe
                        self.log("Safety mode switched ON for the real robot", "warn")
                else:
                    from r1.loco import Loco
                    robot = RealRobot(interface, confirm=False, control=False)
                robot.set_safety(**self.safety)
                robot.connect()
                if kind == "real_walk":
                    self.loco = Loco(interface)
                    if not self._fake_robot:
                        self._check_walking_controller()
            except Exception as e:
                self.log(f"Could not start {BACKENDS[kind]}: {e}", "error")
                if kind != "sim":
                    self.log("Falling back to the simulator", "warn")
                    return self.switch_backend("sim")
                raise
            self.robot, self.backend, self.interface = robot, kind, interface
            self._heat_seen = {}
            self.log(f"Backend: {BACKENDS[kind]}" + (f" on {interface}" if kind != "sim" else ""))

    def _check_walking_controller(self) -> None:
        # Joint control releases Unitree's controller and nothing turns it back on by itself
        try:
            mode = self.loco.controller_mode()
        except Exception as e:
            mode = None
            self.log(f"Couldn't ask which controller is active: {e}", "warn")
        if mode == "":
            self.log("Unitree's walking controller is off (joint control switched it off). "
                     "Restart the robot, or turn it back on from the remote, before walking.", "error")
        elif mode is None:
            self.log("The robot's motion switcher didn't answer: walking commands may fail", "warn")

    def _shutdown(self) -> None:
        if self.robot is not None:
            try:
                self.robot.disconnect()
            except Exception as e:
                self.log(f"Disconnect error: {e}", "warn")
        self.robot, self.loco = None, None

    def close(self) -> None:
        self.stop()   # outside the lock: the motion thread needs it to finish
        with self._lock:
            self._shutdown()

    def set_fixed_base(self, value: bool) -> None:
        self._require("sim", "Pinning only applies to the simulator")
        self.switch_backend("sim", fixed_base=value)

    def reset_sim(self) -> None:
        self._require("sim", "Reset only applies to the simulator")
        self.stop()
        self.robot.reset()
        self.log("Simulator reset")

    # ---- Motions ----

    def run_gesture(self, gid: str, params: dict | None = None) -> None:
        g = self.registry.get(gid)
        if g.kind == "python":
            try:
                params = g.check_params(params)   # reject bad settings now, not halfway through the motion
            except ValueError as e:
                raise SessionError(str(e)) from None
        self._start_motion(g.label, lambda robot: g.run(robot, **(params or {})), gid)

    def run_keyframes(self, keyframes: list[dict], return_home: bool = False, label: str = "Preview") -> None:
        from r1.gestures import validate_keyframes
        clean = validate_keyframes({"keyframes": keyframes, "return_home": return_home})
        self._start_motion(label, lambda robot: run_keyframes(robot, clean["keyframes"], clean["return_home"]))

    def _start_motion(self, label: str, fn: Callable[[Robot], None], gid: str | None = None) -> None:
        with self._lock:
            self._require_joint_control()
            if self.busy:
                raise SessionError(f"'{self.busy}' is running. Press STOP first.")
            robot = self.robot
            hot = [m for m in motor_heat(robot.get_state())["motors"] if m["level"] == "hot"]
            if hot:
                raise SessionError(f"The {hot[0]['label']} motor is {hot[0]['temp']}°C. "
                                   "Let it cool down before starting a motion.")
            robot.clear_cancel()
            self.busy = label
            self.busy_id = gid

        def runner():
            try:
                fn(robot)
                self.log(f"✓ {label}")
            except MotionCancelled:
                self.log(f"■ {label} stopped", "warn")
            except Exception as e:
                self.log(f"✗ {label}: {type(e).__name__}: {e}", "error")
                traceback.print_exc()
            finally:
                with self._lock:
                    self.busy = None
                    self.busy_id = None

        self.log(f"▶ {label}")
        self._motion_thread = threading.Thread(target=runner, daemon=True)
        self._motion_thread.start()

    def stop(self) -> None:
        """Emergency stop: cancel the running motion, then hold every joint where it is."""
        with self._lock:
            robot, thread = self.robot, self._motion_thread
        if robot is None:
            return
        robot.cancel_motion()
        if thread and thread.is_alive():
            thread.join(timeout=2.0)
        robot.clear_cancel()
        if self.backend in ("sim", "real"):
            robot.hold_current_pose()
        self._loco_cmd = None   # a move still waiting to be sent must not undo the stop
        if self.loco is not None:
            try:
                self.loco.stop()
            except Exception as e:
                self.log(f"Loco stop failed: {e}", "error")

    def set_joints(self, joints: dict[str, float]) -> None:
        self._require_joint_control()
        if self.busy:
            raise SessionError(f"'{self.busy}' is running. Press STOP first.")
        self.robot.set_joints({JointId[n]: float(v) for n, v in joints.items()})

    def jog(self, deltas: dict[str, float]) -> None:
        """Nudge joints relative to their current targets (keyboard/gamepad teleop)."""
        self._require_joint_control()
        if self.busy:
            return
        targets = self.robot.targets()
        new = {}
        for name, d in deltas.items():
            jid = JointId[name]
            cur = targets[jid].position if jid in targets else 0.0
            new[jid] = clamp_joint(jid, cur + max(-0.2, min(0.2, float(d))))
        self.robot.set_joints(new)

    def set_safety(self, enabled: bool | None = None, max_speed_deg: float | None = None,
                   gain_scale: float | None = None) -> None:
        self._require_joint_control()
        self.robot.set_safety(enabled, max_speed_deg, gain_scale)
        self.safety = self.robot.safety.to_json()
        s = self.safety
        self.log(f"Safety mode {'ON' if s['enabled'] else 'OFF'}: max {s['max_speed_deg']:.0f}°/s, "
                 f"stiffness {s['gain_scale'] * 100:.0f}%", "info" if s["enabled"] else "warn")

    # ---- Walking (real_walk only) ----

    def loco_action(self, action: str) -> None:
        from r1.loco import Loco
        self._require("real_walk", "Walking needs the real robot's own controller (not in the simulator)")
        if action not in Loco.ACTIONS:
            raise SessionError(f"Unknown action '{action}'")
        try:
            getattr(self.loco, action)()
        except RuntimeError as e:
            self.log(f"Walking: {action.replace('_', ' ')} failed: {e}", "error")
            raise SessionError(f"{action.replace('_', ' ').capitalize()} failed: {e}") from None
        self.log(f"Walking: {action.replace('_', ' ')}")

    def loco_move(self, vx: float, vy: float, wz: float) -> None:
        """Returns at once; the sender thread delivers the newest command."""
        self._require("real_walk", "Walking needs the real robot's own controller (not in the simulator)")
        self._loco_cmd = (float(vx), float(vy), float(wz), time.monotonic())
        self._loco_wake.set()

    def _loco_sender(self) -> None:
        while True:
            self._loco_wake.wait()
            self._loco_wake.clear()
            cmd, self._loco_cmd = self._loco_cmd, None
            loco = self.loco
            if cmd is None or loco is None or time.monotonic() - cmd[3] > 0.5:
                continue   # nothing to send, or too old to still mean anything
            try:
                loco.move(*cmd[:3])
            except Exception as e:
                if time.monotonic() - self._loco_err_at > 5:   # don't flood the log at 10 Hz
                    self._loco_err_at = time.monotonic()
                    self.log(f"Walking command failed: {e}", "error")

    # ---- Telemetry ----

    def status(self) -> dict:
        return {"backend": self.backend, "backend_label": BACKENDS.get(self.backend, ""),
                "interface": self.interface, "fixed_base": self.fixed_base, "busy": self.busy, "busy_id": self.busy_id,
                "safety": self.safety, "fake_robot": self._fake_robot,
                "robot_error": getattr(self.robot, "loop_error", None),
                "joint_control": self.backend in ("sim", "real"), "walking": self.backend == "real_walk"}

    def snapshot(self) -> tuple[dict, dict, tuple | None]:
        """(joint table for the UI, raw positions for the 3D mirror, base pose)."""
        with self._lock:
            robot = self.robot
        if robot is None:
            return {}, {}, None
        s = robot.get_state()
        targets = robot.targets()
        joints = {}
        for jid, js in s.joints.items():
            t = targets.get(jid)
            joints[jid.name] = [round(js.position, 4), round(js.velocity, 3), round(js.torque, 2),
                                round(t.position, 4) if t else None, round(js.temperature)]
        imu = {"rpy": [round(math.degrees(v), 2) for v in s.imu.rpy],
               "gyro": [round(v, 3) for v in s.imu.gyroscope]}
        heat = motor_heat(s)
        self._log_heat(heat)
        return ({"joints": joints, "imu": imu, "connected": s.connected, "heat": heat},
                s.positions(), s.base_pose)

    def _log_heat(self, heat: dict) -> None:
        """One log line when a motor gets warm or hot, and one when it has cooled down."""
        now = {m["name"]: m for m in heat["motors"]}
        for name, m in now.items():
            if m["level"] == "hot" and self._heat_seen.get(name) != "hot":
                self._heat_seen[name] = "hot"
                self.log(f"The {m['label']} motor is {m['temp']}°C: too hot. Stop and let it cool down. "
                         "New motions are refused until it does.", "error")
            elif m["level"] == "warm" and name not in self._heat_seen:
                self._heat_seen[name] = "warm"
                self.log(f"The {m['label']} motor is warm ({m['temp']}°C). Give it a break soon.", "warn")
        for name in [n for n in self._heat_seen if n not in now]:
            del self._heat_seen[name]
            self.log(f"The {name_label(name)} motor has cooled down")

    # ---- Helpers ----

    def _require(self, backend: str, msg: str) -> None:
        if self.backend != backend:
            raise SessionError(msg)

    def _require_joint_control(self) -> None:
        if self.backend not in ("sim", "real"):
            raise SessionError("Joint control is off while Unitree's walking controller is in charge")


def name_label(name: str) -> str:
    """L_KNEE → "left knee"."""
    side, _, rest = name.partition("_")
    if side in ("L", "R"):
        return ("left " if side == "L" else "right ") + rest.lower().replace("_", " ")
    return name.lower().replace("_", " ")


def motor_heat(state) -> dict:
    """Motors that are warm, hot, or still cooling down (above COOLED_C), hottest first, and the worst level."""
    motors = []
    for jid, js in state.joints.items():
        if js.temperature >= COOLED_C:
            level = "hot" if js.temperature >= HOT_C else "warm" if js.temperature >= WARM_C else "cooling"
            motors.append({"name": jid.name, "label": name_label(jid.name), "temp": round(js.temperature),
                           "level": level})
    motors.sort(key=lambda m: -m["temp"])
    levels = {m["level"] for m in motors}
    return {"level": "hot" if "hot" in levels else "warm" if "warm" in levels else "ok",
            "motors": motors, "warm_c": WARM_C, "hot_c": HOT_C}


def joint_groups() -> list[dict]:
    """Joint metadata for the UI, grouped for the sliders panel."""
    def group(name: str) -> str:
        side = {"L": "Left", "R": "Right"}.get(name[0], "")
        if "HIP" in name or "KNEE" in name or "ANKLE" in name:
            return f"{side} leg"
        if "SHOULDER" in name or "ELBOW" in name or "WRIST" in name:
            return f"{side} arm"
        return "Waist" if name.startswith("WAIST") else "Head"
    out = []
    for jid, spec in JOINT_SPECS.items():
        out.append({"name": jid.name, "slot": jid.value, "group": group(jid.name),
                    "lower": spec.lower, "upper": spec.upper, "max_torque": spec.max_torque,
                    "in_sim": spec.mjcf_name is not None})
    return out
