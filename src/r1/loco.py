"""
Walking on the real robot through Unitree's own balance/locomotion controller (LocoClient).
Not available in the simulator: the sim has no walking controller.

Speeds are clipped to conservative limits. Raise them once you trust the setup.
"""
from __future__ import annotations

import json
import threading
import time

from r1.dds import init_dds

MAX_VX, MAX_VY, MAX_WZ = 0.5, 0.3, 1.0   # m/s, m/s, rad/s

# Controller states (SetFsmId / GetFsmId), from unitree_sdk2/include/unitree/robot/r1/loco/r1_loco_client.hpp
FSM_NAMES = {0: "Motors off", 1: "Limp (damping)", 4: "Standing", 701: "Getting up",
             702: "Lying down", 811: "Ready to walk"}

# Only in the C++ SDK so far (r1_loco_api.hpp); the Python client doesn't register them
API_GET_FSM_MODE = 7002
API_SET_SPEED_MODE = 7107

# unitree_sdk2py/rpc/internal.py
RPC_ERRORS = {
    3102: "couldn't send the command (check the network interface)",
    3103: "the walking API isn't registered on the robot",
    3104: "the robot's walking controller didn't answer (is it running, and is the robot in walking mode?)",
    3203: "the robot doesn't support this command",
    3204: "the robot rejected the command's values",
    3205: "another program is controlling the robot",
}


class Loco:
    def __init__(self, interface: str = "eth0") -> None:
        try:
            from unitree_sdk2py.r1.loco.r1_loco_client import LocoClient
        except ImportError as e:
            raise RuntimeError("unitree_sdk2_python is not installed. Run: make install-robot") from e
        init_dds(interface)
        self._c = LocoClient()
        self._c.SetTimeout(3.0)          # each call waits for the robot's reply at most this long
        self._c.Init()
        self._c._RegistApi(API_GET_FSM_MODE, 0)
        self._c._RegistApi(API_SET_SPEED_MODE, 0)
        self._lock = threading.Lock()    # one call at a time: the web app sends from several threads

    # Each move lasts 1 s on the robot, so a stream of calls keeps it walking and
    # losing the connection stops it within a second.
    def move(self, vx: float, vy: float, wz: float) -> None:
        clip = lambda v, m: max(-m, min(m, v))
        self._call(self._c.SetVelocity, clip(vx, MAX_VX), clip(vy, MAX_VY), clip(wz, MAX_WZ), 1.0)

    def _call(self, fn, *args) -> None:
        # The SDK's own Move()/Damp()/... drop the result code, so failures would pass silently.
        # These call the underlying API and raise when the robot didn't accept the command.
        with self._lock:
            code = fn(*args)
        if code:
            raise RuntimeError(RPC_ERRORS.get(code, f"the robot refused the command (code {code})"))

    def stop(self) -> None: self._call(self._c.SetVelocity, 0.0, 0.0, 0.0, 1.0)
    def damp(self) -> None: self._call(self._c.SetFsmId, 1)
    def stance(self) -> None: self._call(self._c.SetFsmId, 4)
    def start(self) -> None: self._call(self._c.SetFsmId, 811)
    def stand_up(self) -> None:
        # As GetUp() in Unitree's C++ client: stand (4), give it 3 s, then the get-up move (701)
        self._call(self._c.SetFsmId, 4)
        time.sleep(3)
        self._call(self._c.SetFsmId, 701)
    def lie_down(self) -> None: self._call(self._c.SetFsmId, 702)
    def wave_hand(self) -> None: self._call(self._c.SetTaskId, 0)
    def shake_hand(self) -> None:
        # Alternates, starting with "offer the hand" (2), then "withdraw it" (3), as Unitree's clients do
        self._hand_out = not getattr(self, "_hand_out", False)
        self._call(self._c.SetTaskId, 2 if self._hand_out else 3)

    def set_speed_mode(self, mode: int) -> None:
        """Unitree's speed setting. The values aren't documented; 0 is the default."""
        self._call(lambda: self._c._Call(API_SET_SPEED_MODE, json.dumps({"data": int(mode)}))[0])

    def fsm(self) -> int | None:
        """The controller's current state (see FSM_NAMES), None when it doesn't answer."""
        with self._lock:   # the R1 Python client registers this API but has no method for it
            code, data = self._c._Call(7001, "{}")
        try:
            return int(json.loads(data)["data"]) if code == 0 else None
        except (TypeError, ValueError, KeyError):
            return None

    def controller_mode(self) -> str | None:
        """Name of Unitree's active controller mode, "" when none (released by joint control),
        None when the motion switcher doesn't answer."""
        from unitree_sdk2py.comm.motion_switcher.motion_switcher_client import MotionSwitcherClient
        msc = MotionSwitcherClient()
        msc.SetTimeout(3.0)
        msc.Init()
        code, result = msc.CheckMode()
        return None if code != 0 or result is None else (result.get("name") or "")

    ACTIONS = ("stop", "damp", "stance", "start", "stand_up", "lie_down", "wave_hand", "shake_hand")
