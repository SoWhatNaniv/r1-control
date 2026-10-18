"""
Live terminal dashboard: joint table + IMU, with single-key gesture commands.
Opens the 3D simulator window alongside by default.

    python -m app.dashboard              # MuJoCo simulator
    python -m app.dashboard real eth0    # physical robot
"""
from __future__ import annotations

import math
import sys
import threading
import time

from rich.console import Console
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.table import Table

from app.keys import KeyReader
from r1 import JOINT_SPECS, MotionController, make_robot

KEYS = {
    "w": ("wave", lambda m: m.wave("right")),
    "W": ("wave left", lambda m: m.wave("left")),
    "u": ("raise arms", lambda m: m.raise_arms()),
    "t": ("t-pose", lambda m: m.t_pose()),
    "f": ("flex", lambda m: m.flex()),
    "c": ("clap", lambda m: m.clap()),
    "l": ("look around", lambda m: m.look_around()),
    "m": ("march", lambda m: m.march()),
    "d": ("dance", lambda m: m.dance()),
    "h": ("home", lambda m: m.home()),
}


def _joint_table(state) -> Table:
    t = Table(box=None, padding=(0, 1), header_style="bold cyan")
    for col, kw in [("Slot", {"style": "dim"}), ("Joint", {}), ("Pos °", {"justify": "right"}),
                    ("Nm", {"justify": "right"}), ("Range", {})]:
        t.add_column(col, **kw)
    for jid, js in state.joints.items():
        spec = JOINT_SPECS[jid]
        frac = (js.position - spec.lower) / (spec.upper - spec.lower)
        n = int(max(0.0, min(1.0, frac)) * 16)
        load = abs(js.torque) / spec.max_torque
        colour = "red" if load > 0.8 else "yellow" if load > 0.5 else "white"
        t.add_row(str(jid.value), jid.name, f"{math.degrees(js.position):+.1f}",
                  f"[{colour}]{js.torque:+.1f}[/{colour}]", "[green]" + "█" * n + "[/green]" + "░" * (16 - n))
    return t


def _side_panel(state, mode: str, busy: str | None) -> Panel:
    r, p, y = (math.degrees(v) for v in state.imu.rpy)
    lines = [f"Backend: [bold]{mode}[/bold]", f"Running: [bold]{busy or '-'}[/bold]", "",
             f"IMU roll {r:+.1f}°  pitch {p:+.1f}°  yaw {y:+.1f}°", "", "[bold]Keys[/bold]"]
    lines += [f"  [cyan]{k}[/cyan]  {name}" for k, (name, _) in KEYS.items()]
    lines += ["  [cyan]q[/cyan]  quit"]
    return Panel("\n".join(lines), title="R1", border_style="green")


def main(mode: str = "mujoco", iface: str = "eth0") -> None:
    robot = make_robot(mode, iface)
    motion = MotionController(robot)
    busy: list[str | None] = [None]

    def run(name, fn):
        busy[0] = name
        try:
            fn(motion)
        finally:
            busy[0] = None

    with robot, KeyReader() as keys, Live(console=Console(), refresh_per_second=10, screen=True) as live:
        while True:
            k = keys.get()
            if k in ("q", "Q"):
                break
            if k in KEYS and busy[0] is None:
                name, fn = KEYS[k]
                threading.Thread(target=run, args=(name, fn), daemon=True).start()
            state = robot.get_state()
            layout = Layout()
            layout.split_row(Layout(Panel(_joint_table(state), title="Joints"), ratio=3),
                             Layout(_side_panel(state, mode, busy[0]), ratio=2))
            live.update(layout)
            time.sleep(0.1)


if __name__ == "__main__":
    main(*sys.argv[1:3])
