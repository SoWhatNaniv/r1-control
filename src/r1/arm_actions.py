"""
The R1's own arm moves (real robot): Unitree's preset actions, plus moves recorded on the robot
with its teaching feature. Follows unitree_sdk2/example/r1/high_level/r1_arm_action_example.cpp.

They need Unitree's walking controller running and the arm SDK released (arm control off):
the robot refuses them otherwise.
"""
from __future__ import annotations

import json
import threading

from r1.dds import init_dds
from r1.loco import RPC_ERRORS

SERVICE = "arm"   # topics rt/api/arm/request and rt/api/arm/response
API_EXECUTE, API_LIST, API_EXECUTE_CUSTOM, API_STOP_CUSTOM = 7106, 7107, 7108, 7113
RELEASE_ID = 99   # lets go of a pose that an action holds at its end
ERRORS = {
    7399: "the robot's arm service had an internal error",
    7400: "the arms are busy: turn arm control off, or wait for the running move to finish",
    7401: "the arms are holding the last move's pose: press Release first",
    7402: "the robot doesn't know that move",
    7403: "the robot couldn't load that move (a recorded move that no longer exists?)",
    7404: "the robot can't do that move in its current state (it needs to be standing or ready to walk)",
    7405: "a recorded move with that name already exists",
    7406: "the battery is too low",
    7407: "a motor is in an error state",
}


class ArmActions:
    def __init__(self, interface: str = "eth0") -> None:
        try:
            from unitree_sdk2py.rpc.client import Client
        except ImportError as e:
            raise RuntimeError("unitree_sdk2_python is not installed. Run: make install-robot") from e
        init_dds(interface)
        self._c = Client(SERVICE, False)
        self._c._SetApiVerson("1.0.0.0")
        for api in (API_EXECUTE, API_LIST, API_EXECUTE_CUSTOM, API_STOP_CUSTOM):
            self._c._RegistApi(api, 0)
        self._c.SetTimeout(20.0)   # a preset only answers once it has finished playing
        self._lock = threading.Lock()

    def _call(self, api: int, parameter: dict) -> str | None:
        with self._lock:
            code, data = self._c._Call(api, json.dumps(parameter))
        if code:
            raise RuntimeError(ERRORS.get(code) or RPC_ERRORS.get(code) or f"the robot refused (code {code})")
        return data

    def list(self) -> tuple[list[dict], list[dict]]:
        """(presets [{"id", "name"}], recorded moves [{"name", "time"}])."""
        data = json.loads(self._call(API_LIST, {}) or "[[], []]")
        return (data[0] if data else []), (data[1] if len(data) > 1 else [])

    def run(self, action_id: int) -> None:
        """Play a preset. Blocks until it has finished."""
        self._call(API_EXECUTE, {"action_id": int(action_id)})

    def release(self) -> None:
        self.run(RELEASE_ID)

    def run_recorded(self, name: str) -> None:
        """Start a recorded move (returns at once; the robot lets go of the arms when it ends)."""
        self._call(API_EXECUTE_CUSTOM, {"action_name": str(name)})

    def stop_recorded(self) -> None:
        self._call(API_STOP_CUSTOM, {})
