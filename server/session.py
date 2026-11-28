"""
RobotSession: the one place that owns the robot. Every browser talks to it.

Backends:
  sim        official R1 model in MuJoCo (headless, the browser draws it)
  sim_walk   the same, with a stand-in for Unitree's walking controller (simulator/pretend.py)
  real       physical robot, low-level joint control (Unitree's balance controller is OFF)
  real_walk  physical robot under Unitree's walking controller: walking and the robot's own
             moves through its services, and with "arm control" on our arms/waist/head
             motions through the arm SDK while it keeps the legs

The two walking backends behave the same, so everything can be rehearsed in the simulator.

One motion runs at a time. stop() cancels it and freezes every joint where it is.
"""
from __future__ import annotations

import collections
import math
import re
import threading
import time
import traceback
from pathlib import Path
from typing import Callable

from r1.gestures import GestureRegistry, run_keyframes
from r1.joints import ARM_SDK_JOINTS, JOINT_SPECS, JointId, clamp_joint
from r1.loco import FSM_NAMES
from r1.robot import ArmSdkRobot, MotionCancelled, RealRobot, Robot

BACKENDS = {
    "sim": "Simulator",
    "sim_walk": "Simulator: walking",
    "real": "Real robot: joint control",
    "real_walk": "Real robot: walking",
}
JOINT_BACKENDS = ("sim", "real")      # we drive every motor
WALK_BACKENDS = ("sim_walk", "real_walk")   # a walking controller drives the legs
SIM_BACKENDS = ("sim", "sim_walk")
SOUNDS = Path(__file__).resolve().parent.parent / "sounds"

# Motor temperature limits (°C). Cautious guesses until Unitree gives the R1's real ones.
WARM_C = 65.0   # warn: give it a break soon
HOT_C = 80.0    # new motions are refused until it cools down
COOLED_C = WARM_C - 5   # back to normal only below this, so a motor at the line doesn't flood the log


class SessionError(Exception):
    """Something the user did that we refuse, with a message to show in the UI."""


def sound_file(name: str) -> Path:
    """The WAV file `name` in SOUNDS, refusing anything that could point elsewhere."""
    if not re.fullmatch(r"[\w\- ().]{1,80}\.wav", name or "", re.ASCII) or name.startswith("."):
        raise SessionError(f"'{name}' isn't a valid sound name (letters, digits, spaces, - _ . and .wav)")
    return SOUNDS / name


class RobotSession:
    def __init__(self, registry: GestureRegistry, desktop_viewer: bool = False, fake_robot: bool = False) -> None:
        self.registry = registry
        self._desktop_viewer = desktop_viewer
        self._fake_robot = fake_robot   # tools/fake_robot.py: skip Unitree's motion-switcher handshake
        self.safety = {"enabled": False, "max_speed_deg": 30.0, "gain_scale": 0.5}
        self._lock = threading.RLock()
        self.robot: Robot | None = None
        self.loco = None
        self.arms = None    # the robot's own arm moves (ArmActions / SimArmActions), walking backends
        self._audio = None  # r1.audio.Audio, created on first use on the real robot
        self.fsm: int | None = None   # walking controller state, polled
        self.led: list[int] | None = None
        self.volume: int | None = None
        self.speed_mode: int | None = None
        self.busy_kind: str | None = None   # "motion" or "arm_action"
        self._sound_thread: threading.Thread | None = None
        self._browser_sound = False
        self.hebrew_voice = "espeak"   # free for any use; "piper" sounds natural but is non-commercial only
        self._clips: collections.OrderedDict[str, bytes] = collections.OrderedDict()   # Hebrew speech for the browser
        self._clip_seq = 0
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
        self._fsm_poke = threading.Event()   # set after a controller command: re-read the state now
        threading.Thread(target=self._fsm_poller, daemon=True, name="fsm-poller").start()
        self.switch_backend("sim")

    # ---- Logging (shown in the UI) ----

    def log(self, msg: str, level: str = "info", **extra) -> None:
        """extra: browser instructions riding on the entry (say=text, sound=name, sound_stop=True)."""
        with self._log_lock:
            self._log_seq += 1
            self._logs.append({"seq": self._log_seq, "t": time.time(), "level": level, "msg": msg, **extra})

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
            robot = None
            try:
                if kind in SIM_BACKENDS:
                    from simulator.mujoco_robot import MujocoRobot
                    robot = MujocoRobot(viewer=self._desktop_viewer, fixed_base=self.fixed_base,
                                        walking=kind == "sim_walk")
                elif kind == "real":
                    robot = RealRobot(interface, confirm=False, control=True, release_mode=not self._fake_robot)
                else:
                    robot = ArmSdkRobot(interface)
                if kind not in SIM_BACKENDS and not self.safety["enabled"]:
                    self.safety["enabled"] = True   # every new hardware connection starts safe
                    self.log("Safety mode switched ON for the real robot", "warn")
                robot.set_safety(**self.safety)
                robot.connect()
                if kind == "sim_walk":
                    from simulator.pretend import SimArmActions, SimLoco
                    self.arms = SimArmActions(robot)
                    self.loco = SimLoco(robot, self.arms)
                elif kind == "real_walk":
                    from r1.arm_actions import ArmActions
                    from r1.loco import Loco
                    self.loco = Loco(interface)
                    self.arms = ArmActions(interface)
                    if not self._fake_robot:
                        self._check_walking_controller()
            except Exception as e:
                self.log(f"Could not start {BACKENDS[kind]}: {e}", "error", quiet=kind == "sim")   # sim: raised below
                if robot is not None:   # connected, but a later step failed: don't leave it listening
                    try:
                        robot.disconnect()
                    except Exception:
                        pass
                self.loco = self.arms = None
                if kind != "sim":
                    self.log("Falling back to the simulator", "warn")
                    return self.switch_backend("sim")
                raise
            self.robot, self.backend, self.interface = robot, kind, interface
            self._heat_seen = {}
            self.fsm = self.loco.fsm() if kind == "sim_walk" else None
            self.log(f"Backend: {BACKENDS[kind]}" + (f" on {interface}" if kind not in SIM_BACKENDS else ""))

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
        self.robot, self.loco, self.arms, self.fsm, self.speed_mode = None, None, None, None, None

    def close(self) -> None:
        self.stop()   # outside the lock: the motion thread needs it to finish
        with self._lock:
            self._shutdown()

    def set_fixed_base(self, value: bool) -> None:
        self._require("sim", "Pinning only applies to the simulator (the walking one is always held up)")
        self.switch_backend("sim", fixed_base=value)

    def reset_sim(self) -> None:
        if self.backend not in SIM_BACKENDS:
            raise SessionError("Reset only applies to the simulator")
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

    def _start_motion(self, label: str, fn: Callable[[Robot], None], gid: str | None = None,
                      kind: str = "motion") -> None:
        with self._lock:
            if kind == "motion":
                self._require_joint_control()
            if self.busy:
                raise SessionError(f"'{self.busy}' is running. Press STOP first.")
            robot = self.robot
            hot = [m for m in motor_heat(robot.get_state())["motors"] if m["level"] == "hot"]
            if hot:
                raise SessionError(f"The {hot[0]['label']} motor is {hot[0]['temp']}°C. "
                                   "Let it cool down before starting a motion.")
            robot.clear_cancel()
            skipped = getattr(robot, "skipped", None)
            if skipped is not None:
                skipped.clear()
            self.busy = label
            self.busy_id = gid
            self.busy_kind = kind

        def runner():
            try:
                fn(robot)
                self.log(f"✓ {label}")
            except MotionCancelled:
                self.log(f"■ {label} stopped", "warn")
            except RuntimeError as e:   # the robot (or its stand-in) refused: the message says why
                self.log(f"✗ {label}: {e}", "error")
            except Exception as e:
                self.log(f"✗ {label}: {type(e).__name__}: {e}", "error")
                traceback.print_exc()
            finally:
                if skipped:
                    names = ", ".join(name_label(j.name) for j in sorted(skipped))
                    self.log(f"{label}: skipped the {names}. The walking controller moves those.", "warn")
                with self._lock:
                    self.busy = None
                    self.busy_id = None
                    self.busy_kind = None

        self.log(f"▶ {label}")
        self._motion_thread = threading.Thread(target=runner, daemon=True)
        self._motion_thread.start()

    def stop(self) -> None:
        """Emergency stop: cancel the running motion, hold every joint we drive where it is,
        stop walking and any sound."""
        robot = self._cancel_motion()
        if robot is None:
            return
        if self.backend in JOINT_BACKENDS or getattr(robot, "engaged", False):
            robot.hold_current_pose()
        self.stop_sound(quiet=True)
        self._loco_cmd = None   # a move still waiting to be sent must not undo the stop
        if self.loco is not None:
            try:
                self.loco.stop()
            except Exception as e:
                self.log(f"Loco stop failed: {e}", "error")

    def _cancel_motion(self) -> Robot | None:
        """End the running gesture or robot move (if any) and wait for it. Returns the robot."""
        with self._lock:
            robot, thread = self.robot, self._motion_thread
        if robot is None:
            return None
        robot.cancel_motion()
        if self.busy_kind == "arm_action":
            self._stop_arm_action()
        if thread and thread.is_alive():
            thread.join(timeout=2.0)
        robot.clear_cancel()
        return robot

    def _stop_arm_action(self) -> None:
        arms = self.arms
        try:
            if hasattr(arms, "cancel"):
                arms.cancel()            # simulator
            else:
                arms.stop_recorded()     # a recorded move stops; a preset finishes on its own
        except Exception as e:
            self.log(f"The robot's own move couldn't be stopped: {e}. It finishes by itself.", "warn")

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
        # Also while walking with arm control off: it applies once arm control is turned on
        self.robot.set_safety(enabled, max_speed_deg, gain_scale)
        self.safety = self.robot.safety.to_json()
        s = self.safety
        self.log(f"Safety mode {'ON' if s['enabled'] else 'OFF'}: max {s['max_speed_deg']:.0f}°/s, "
                 f"stiffness {s['gain_scale'] * 100:.0f}%", "info" if s["enabled"] else "warn")

    # ---- Walking (real_walk only) ----

    def loco_action(self, action: str) -> None:
        from r1.loco import Loco
        self._require_walking()
        if action not in Loco.ACTIONS:
            raise SessionError(f"Unknown action '{action}'")
        try:
            getattr(self.loco, action)()
        except RuntimeError as e:
            self.log(f"Walking: {action.replace('_', ' ')} failed: {e}", "error", quiet=True)   # the raise tells the clicker
            raise SessionError(f"{action.replace('_', ' ').capitalize()} failed: {e}") from None
        self.log(f"Walking: {action.replace('_', ' ')}")
        self._fsm_poke.set()   # the badge shows the new state at once, not up to 2 s later

    def loco_move(self, vx: float, vy: float, wz: float) -> None:
        """Returns at once; the sender thread delivers the newest command."""
        self._require_walking()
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

    def set_speed_mode(self, mode: int) -> None:
        self._require_walking()
        mode = int(mode)
        if not 0 <= mode <= 3:
            raise SessionError("Speed mode is 0 to 3")
        try:
            self.loco.set_speed_mode(mode)
        except RuntimeError as e:
            raise SessionError(f"Speed mode failed: {e}") from None
        self.speed_mode = mode
        self.log(f"Walking: speed mode {mode}")

    def _fsm_poller(self) -> None:
        while True:
            self._fsm_poke.wait(2.0)
            self._fsm_poke.clear()
            loco = self.loco
            try:
                fsm = loco.fsm() if loco is not None else None
            except Exception:
                fsm = None
            if loco is self.loco:   # not switched meanwhile
                self.fsm = fsm

    # ---- Arm control while walking (arm SDK) ----

    def set_arm_control(self, on: bool) -> None:
        self._require_walking()
        robot = self.robot
        if on:
            if robot.engaged:
                return
            if self.busy:
                raise SessionError(f"'{self.busy}' is running. Wait for it or press STOP.")
            robot.engage()
            self.log("Arm control ON: the arms, waist turn and head follow this app. "
                     "The walking controller keeps the legs.")
        else:
            if not robot.engaged:
                return
            self._cancel_motion()   # a gesture on the arms ends; walking carries on
            robot.release(wait=True)
            self.log("Arm control OFF: the walking controller has the arms back")

    # ---- The robot's own arm moves (walking backends) ----

    def arm_action_list(self) -> dict:
        self._require_walking()
        arms = self.arms   # a backend switch on another thread may clear self.arms
        if arms is None:
            raise SessionError("Still connecting to the robot. Try again in a moment.")
        try:
            presets, recorded = arms.list()
        except RuntimeError as e:
            raise SessionError(f"Couldn't get the robot's moves: {e}") from None
        return {"presets": presets, "recorded": recorded, "simulated": self.backend == "sim_walk"}

    def run_arm_action(self, action_id: int | None = None, name: str | None = None) -> None:
        self._require_walking()
        arms = self.arms   # a backend switch on another thread may clear self.arms
        if arms is None or self.robot is None:
            raise SessionError("Still connecting to the robot. Try again in a moment.")
        if self.robot.engaged:
            raise SessionError("Turn arm control off first: the robot's own moves need the arms")
        if action_id is not None:
            aid = int(action_id)
            self._start_motion(f"Robot move: {name or aid}", lambda robot: arms.run(aid), kind="arm_action")
        elif name:
            self._start_motion(f"Robot move: {name}", lambda robot: arms.run_recorded(str(name)), kind="arm_action")
        else:
            raise SessionError("Which move?")

    # ---- Voice, sounds and lights (every backend) ----

    def _voice(self):
        """r1.audio.Audio on the real robot, None in the simulator (the browser speaks instead)."""
        if self.backend in SIM_BACKENDS:
            return None
        if self._audio is None:
            from r1.audio import Audio
            try:
                self._audio = Audio(self.interface)
            except RuntimeError as e:
                raise SessionError(f"The robot's voice isn't available: {e}") from None
        return self._audio

    def say(self, text: str) -> None:
        text = " ".join(str(text).split())[:300]
        if not text:
            raise SessionError("Type something to say")
        from r1 import speech
        if speech.has_hebrew(text):
            return self._say_hebrew(text)
        voice = self._voice()
        if voice is None:
            self.log(f"🗣 {text}", say=text)
            return
        try:
            voice.say(text)
        except RuntimeError as e:
            raise SessionError(f"Speech failed: {e}") from None
        self.log(f"🗣 Robot says: {text}")

    def _say_hebrew(self, text: str) -> None:
        """The robot's voice can't speak Hebrew: make the audio here and play it like a sound file."""
        from r1 import speech
        try:
            pcm = speech.synthesize(text, self.hebrew_voice)
        except RuntimeError as e:
            raise SessionError(f"Hebrew speech failed: {e}") from None
        voice = self._voice()
        if voice is None:   # simulator: the browser plays the clip
            from r1.audio import pcm_to_wav
            self._clip_seq += 1
            clip = f"{self._clip_seq}.wav"
            self._clips[clip] = pcm_to_wav(pcm)
            while len(self._clips) > 10:
                self._clips.popitem(last=False)
            self.log(f"🗣 {text}", say=text, clip=clip)
            self._browser_sound = True
            return
        self._play_pcm(voice, pcm, f"🗣 Robot says: {text}")

    def speech_clip(self, clip: str) -> bytes:
        try:
            return self._clips[clip]
        except KeyError:
            raise SessionError("That speech has expired") from None

    def set_hebrew_voice(self, voice: str) -> None:
        from r1 import speech
        if voice not in speech.VOICES:
            raise SessionError(f"Unknown voice '{voice}'")
        if not speech.available()[voice]:
            raise SessionError("The natural Hebrew voice isn't installed. Run: make hebrew-voice" if voice == "piper"
                               else "eSpeak isn't installed. Run: bash setup.sh")
        self.hebrew_voice = voice
        self.log(f"Hebrew voice: {speech.VOICES[voice]}", "warn" if voice == "piper" else "info")

    def set_volume(self, percent: int) -> None:
        percent = max(0, min(100, int(percent)))
        voice = self._voice()
        if voice is not None:
            try:
                voice.set_volume(percent)
            except RuntimeError as e:
                raise SessionError(f"Volume failed: {e}") from None
        self.volume = percent

    def set_led(self, r: int, g: int, b: int) -> None:
        rgb = [max(0, min(255, int(v))) for v in (r, g, b)]
        voice = self._voice()
        if voice is not None:
            try:
                voice.led(*rgb)
            except RuntimeError as e:
                raise SessionError(f"Lights failed: {e}") from None
        self.led = rgb

    def play_sound(self, name: str) -> None:
        path = sound_file(name)
        if not path.is_file():
            raise SessionError(f"There is no sound called '{name}'")
        voice = self._voice()
        if voice is None:
            self.log(f"♪ {name}", sound=name)
            self._browser_sound = True   # STOP then tells the browser to stop it too
            return
        from r1.audio import load_wav
        try:
            pcm = load_wav(path)
        except (OSError, ValueError, EOFError) as e:
            raise SessionError(f"Couldn't read {name}: {e}") from None
        self._play_pcm(voice, pcm, f"♪ Robot plays {name}")

    def _play_pcm(self, voice, pcm: bytes, message: str) -> None:
        """Stream audio to the robot's speaker in the background (it takes as long as the sound)."""
        self.stop_sound(quiet=True)

        def play():
            try:
                voice.play(pcm)
            except RuntimeError as e:
                self.log(f"Sound failed: {e}", "error")

        self.log(message)
        self._sound_thread = threading.Thread(target=play, daemon=True)
        self._sound_thread.start()

    def stop_sound(self, quiet: bool = False) -> None:
        if self.backend in SIM_BACKENDS:
            if not quiet or self._browser_sound:
                self.log("♪ Sound stopped", sound_stop=True)
            self._browser_sound = False
            return
        thread = self._sound_thread
        if thread is None or not thread.is_alive():
            if quiet:
                return
        try:
            self._voice().stop()
        except Exception as e:
            if not quiet:
                raise SessionError(f"Couldn't stop the sound: {e}") from None
        if thread is not None:
            thread.join(timeout=2.0)

    # ---- Telemetry ----

    def status(self) -> dict:
        return {"backend": self.backend, "backend_label": BACKENDS.get(self.backend, ""),
                "interface": self.interface, "fixed_base": self.fixed_base, "busy": self.busy, "busy_id": self.busy_id,
                "safety": self.safety, "fake_robot": self._fake_robot,
                "robot_error": getattr(self.robot, "loop_error", None),
                "joint_control": self._joint_control_ok(), "walking": self.backend in WALK_BACKENDS,
                "simulated": self.backend in SIM_BACKENDS,
                "arm_control": bool(getattr(self.robot, "engaged", False)) if self.backend in WALK_BACKENDS else None,
                "upper_body": [j.name for j in ARM_SDK_JOINTS] if self.backend in WALK_BACKENDS else None,
                "busy_kind": self.busy_kind,
                "fsm": self.fsm, "fsm_label": FSM_NAMES.get(self.fsm, f"State {self.fsm}") if self.fsm is not None else None,
                "speed_mode": self.speed_mode, "led": self.led, "volume": self.volume,
                "hebrew_voice": self.hebrew_voice}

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

    def _require_walking(self) -> None:
        if self.backend not in WALK_BACKENDS:
            raise SessionError("This needs a walking mode: choose 'Simulator: walking' or "
                               "'Real robot: walking' in the Robot tab")
        if self.loco is None:   # mid-switch: the backend is set, the clients aren't yet
            raise SessionError("Still connecting to the robot. Try again in a moment.")

    def _joint_control_ok(self) -> bool:
        return self.backend in JOINT_BACKENDS or bool(getattr(self.robot, "engaged", False))

    def _require_joint_control(self) -> None:
        if not self._joint_control_ok():
            raise SessionError("The walking controller has the arms. Turn arm control on (Walk tab) to move them.")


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
