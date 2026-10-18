"""
Gesture registry. Two kinds, both show up as buttons in the web app:

1. Python gestures: any .py file in the gestures/ folder. Decorate a function:

       from r1.gestures import gesture

       @gesture(label="Wave", category="Arms", params={"arm": ["right", "left"], "reps": (1, 10, 3)})
       def wave(robot, motion, arm="right", reps=3):
           motion.wave(arm, reps)

   params: a list = dropdown (first item is the default), (min, max, default) = number,
   True/False = checkbox. Use robot.wait() instead of time.sleep() so STOP works.

2. Keyframe gestures: JSON files in gestures/keyframes/, usually recorded in the web editor:

       {"label": "Salute", "category": "Recorded", "return_home": true,
        "keyframes": [{"duration": 1.0, "hold": 0.5, "pose": {"R_SHOULDER_PITCH": -1.2, ...}}]}

Add or delete a file, press "Reload" in the app (or call registry.reload()), done.
"""
from __future__ import annotations

import importlib.util
import json
import math
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from r1.joints import JointId
from r1.motion import MotionController
from r1.robot import Robot

_pending: list["Gesture"] = []   # filled by @gesture while a plugin file is imported


@dataclass
class Gesture:
    id: str
    label: str
    category: str
    kind: str                       # "python" | "keyframes"
    params: dict[str, Any] = field(default_factory=dict)
    description: str = ""
    source: str = ""                # file it came from
    fn: Callable | None = None
    keyframes: list[dict] | None = None
    return_home: bool = False

    def run(self, robot: Robot, **kwargs) -> None:
        if self.kind == "python":
            self.fn(robot, MotionController(robot), **self.check_params(kwargs))
        else:
            run_keyframes(robot, self.keyframes, self.return_home)

    def defaults(self) -> dict[str, Any]:
        out = {}
        for name, spec in self.params.items():
            if isinstance(spec, list):
                out[name] = spec[0]
            elif isinstance(spec, tuple):
                out[name] = spec[2]
            else:
                out[name] = spec
        return out

    def check_params(self, given: dict | None) -> dict[str, Any]:
        """Defaults filled in, numbers clamped to their range, anything else rejected with ValueError."""
        given = given or {}
        unknown = set(given) - set(self.params)
        if unknown:
            raise ValueError(f"{self.label} has no setting {', '.join(sorted(unknown))}")
        out = self.defaults()
        for name, value in given.items():
            spec = self.params[name]
            if isinstance(spec, list):
                if value not in spec:
                    raise ValueError(f"{name} must be one of: {', '.join(map(str, spec))}")
            elif isinstance(spec, tuple):
                if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
                    raise ValueError(f"{name} must be a number")
                lo, hi, default = spec
                value = min(max(value, lo), hi)
                if all(isinstance(x, int) for x in spec):
                    value = int(round(value))
            else:
                value = bool(value)
            out[name] = value
        return out

    def to_json(self) -> dict:
        params = []
        for name, spec in self.params.items():
            if isinstance(spec, list):
                params.append({"name": name, "type": "choice", "choices": spec, "default": spec[0]})
            elif isinstance(spec, tuple):
                params.append({"name": name, "type": "number", "min": spec[0], "max": spec[1], "default": spec[2]})
            else:
                params.append({"name": name, "type": "bool", "default": bool(spec)})
        d = {"id": self.id, "label": self.label, "category": self.category, "kind": self.kind,
             "params": params, "description": self.description, "source": self.source}
        if self.kind == "keyframes":
            d["keyframes"] = self.keyframes
            d["return_home"] = self.return_home
        return d


def gesture(label: str | None = None, category: str = "Custom", params: dict | None = None):
    """Decorator that registers a Python gesture. The function name becomes its id."""
    def wrap(fn):
        _pending.append(Gesture(id=f"py:{fn.__name__}", label=label or fn.__name__.replace("_", " ").title(),
                                category=category, kind="python", params=params or {},
                                description=(fn.__doc__ or "").strip(), fn=fn))
        return fn
    return wrap


def run_keyframes(robot: Robot, keyframes: list[dict], return_home: bool = False) -> None:
    for kf in keyframes:
        pose = {JointId[name]: float(v) for name, v in kf["pose"].items()}
        robot.move_to_pose(pose, duration=max(0.05, float(kf.get("duration", 1.0))))
        if kf.get("hold", 0) > 0:
            robot.wait(float(kf["hold"]))
    if return_home:
        robot.home(duration=1.0)


def validate_keyframes(data: dict) -> dict:
    """Check a keyframe gesture coming from the UI. Raises ValueError with a readable message."""
    try:
        return _validate_keyframes(data)
    except (TypeError, AttributeError) as e:   # wrong shapes: a list where a dict should be, null numbers
        raise ValueError(f"Malformed gesture data: {e}") from None


def _validate_keyframes(data: dict) -> dict:
    kfs = data.get("keyframes")
    if not isinstance(kfs, list) or not kfs:
        raise ValueError("A gesture needs at least one keyframe")
    clean = []
    for i, kf in enumerate(kfs, 1):
        pose = kf.get("pose") or {}
        unknown = [n for n in pose if n not in JointId.__members__]
        if unknown:
            raise ValueError(f"Keyframe {i}: unknown joints {unknown}")
        dur, hold = float(kf.get("duration", 1.0)), float(kf.get("hold", 0.0))
        if not (0.05 <= dur <= 30 and 0 <= hold <= 30):
            raise ValueError(f"Keyframe {i}: duration must be 0.05-30 s and hold 0-30 s")
        pose = {n: float(v) for n, v in pose.items()}
        if not all(math.isfinite(v) for v in pose.values()):
            raise ValueError(f"Keyframe {i}: every angle must be a number")
        clean.append({"duration": dur, "hold": hold, "pose": pose})
    return {"label": str(data.get("label") or "Untitled")[:60],
            "category": str(data.get("category") or "Recorded")[:30],
            "return_home": bool(data.get("return_home", True)),
            "keyframes": clean}


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return slug[:40] or "gesture"


class GestureRegistry:
    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)
        self.kf_folder = self.folder / "keyframes"
        self.kf_folder.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._reload_lock = threading.Lock()   # loading uses the module-level _pending list
        self._gestures: dict[str, Gesture] = {}
        self.errors: list[str] = []
        self.reload()

    def reload(self) -> None:
        with self._reload_lock:
            self._reload()

    def _reload(self) -> None:
        gestures, errors = {}, []
        for path in sorted(self.folder.glob("*.py")):
            if path.name.startswith("_"):
                continue
            _pending.clear()
            try:
                # A fresh module name each time, so edits to the file are picked up
                spec = importlib.util.spec_from_file_location(f"r1_gesture_{path.stem}_{id(gestures)}", path)
                spec.loader.exec_module(importlib.util.module_from_spec(spec))
            except Exception as e:
                errors.append(f"{path.name}: {type(e).__name__}: {e}")
                continue
            for g in _pending:
                g.source = path.name
                gestures[g.id] = g
        for path in sorted(self.kf_folder.glob("*.json")):
            try:
                data = validate_keyframes(json.loads(path.read_text()))
            except Exception as e:
                errors.append(f"keyframes/{path.name}: {e}")
                continue
            gid = f"kf:{path.stem}"
            gestures[gid] = Gesture(id=gid, label=data["label"], category=data["category"], kind="keyframes",
                                    keyframes=data["keyframes"], return_home=data["return_home"],
                                    source=f"keyframes/{path.name}")
        _pending.clear()
        with self._lock:
            self._gestures, self.errors = gestures, errors

    def all(self) -> list[Gesture]:
        with self._lock:
            return list(self._gestures.values())

    def get(self, gid: str) -> Gesture:
        with self._lock:
            if gid not in self._gestures:
                raise KeyError(f"No gesture '{gid}'")
            return self._gestures[gid]

    def save_keyframes(self, data: dict, gid: str | None = None) -> str:
        """Create (gid=None) or overwrite a keyframe gesture. Returns its id."""
        clean = validate_keyframes(data)
        if gid:
            if not gid.startswith("kf:"):
                raise ValueError("Only recorded (keyframe) gestures can be edited here")
            stem = gid[3:]
        else:
            stem, n = slugify(clean["label"]), 2
            base = stem
            while (self.kf_folder / f"{stem}.json").exists():
                stem, n = f"{base}_{n}", n + 1
        if not re.fullmatch(r"[a-z0-9_]+", stem):
            raise ValueError("Bad gesture id")
        (self.kf_folder / f"{stem}.json").write_text(json.dumps(clean, indent=2))
        self.reload()
        return f"kf:{stem}"

    def delete_keyframes(self, gid: str) -> None:
        if not gid.startswith("kf:") or not re.fullmatch(r"[a-z0-9_]+", gid[3:]):
            raise ValueError("Only recorded (keyframe) gestures can be deleted from the app. "
                             "Delete the .py file to remove a Python gesture.")
        path = self.kf_folder / f"{gid[3:]}.json"
        if not path.exists():
            raise KeyError(f"No gesture '{gid}'")
        path.unlink()
        self.reload()
