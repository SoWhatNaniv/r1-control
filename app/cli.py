"""
r1 — control the Unitree R1 from the terminal.

    r1 demo                      watch every gesture in the 3D simulator
    r1 view                      open the simulator and just look around
    r1 wave --arm left           one gesture
    r1 joint R_ELBOW -30         move one joint (degrees)
    r1 --mode real wave          same thing on the physical robot
"""
from __future__ import annotations

import math
import sys
import time

import click

from r1 import JOINT_SPECS, SIM_JOINTS, JointId, MotionController, make_robot


@click.group()
@click.option("--mode", default="mujoco", show_default=True, type=click.Choice(["mujoco", "sim", "real"]),
              help="mujoco = 3D physics simulator, sim = headless, real = hardware.")
@click.option("--iface", default="eth0", show_default=True, help="Network interface wired to the real robot.")
@click.option("--free", is_flag=True, help="Simulator: let the robot stand on the floor instead of pinning the pelvis.")
@click.option("--hold", is_flag=True, help="Simulator: keep the window open after the command until you close it.")
@click.option("--safe/--no-safety", default=None,
              help="Safety mode (slow & soft). Default: on for --mode real, off in the simulator.")
@click.pass_context
def main(ctx: click.Context, mode: str, iface: str, free: bool, hold: bool, safe: bool | None) -> None:
    ctx.obj = {"mode": mode, "iface": iface, "free": free, "hold": hold,
               "safe": (mode == "real") if safe is None else safe}


def _run(ctx: click.Context, action) -> None:
    o = ctx.obj
    kwargs = {"fixed_base": not o["free"]} if o["mode"] == "mujoco" else {}
    robot = make_robot(o["mode"], o["iface"], **kwargs)
    robot.set_safety(enabled=o["safe"])
    if o["safe"]:
        click.echo(f"Safety mode ON: max {math.degrees(robot.safety.max_speed):.0f}°/s, "
                   f"stiffness {robot.safety.gain_scale:.0%}  (--no-safety to turn off)")
    with robot:
        if o["mode"] == "mujoco":
            time.sleep(1.0)   # let the window appear before moving
        action(robot, MotionController(robot))
        if o["mode"] == "mujoco":
            if o["hold"]:
                click.echo("Close the simulator window to exit.")
                robot.wait_for_viewer_close()
            else:
                time.sleep(1.0)


def _gesture(name: str, help_: str, fn):
    @main.command(name=name, help=help_)
    @click.pass_context
    def _cmd(ctx):
        _run(ctx, lambda r, m: fn(m))
    return _cmd


_gesture("demo", "Run every gesture in sequence.", lambda m: m.demo())
_gesture("raise-arms", "Both arms straight up.", lambda m: m.raise_arms())
_gesture("t-pose", "Arms out to the sides.", lambda m: m.t_pose())
_gesture("flex", "Double-biceps pose.", lambda m: m.flex())
_gesture("clap", "Clap hands.", lambda m: m.clap())
_gesture("look-around", "Turn the waist left and right.", lambda m: m.look_around())
_gesture("lean", "Lean the torso side to side.", lambda m: m.lean())
_gesture("march", "Lift the knees in turn (legs in the air in the pinned sim).", lambda m: m.march())
_gesture("dance", "A short dance.", lambda m: m.dance())
_gesture("nod", "Nod the head (real robot only: the sim model has no head joints).", lambda m: m.nod())
_gesture("home", "Return every joint to the zero pose.", lambda m: m.home())


@main.command()
@click.option("--arm", default="right", type=click.Choice(["right", "left"]), show_default=True)
@click.option("--reps", default=3, show_default=True)
@click.pass_context
def wave(ctx, arm: str, reps: int):
    """Wave hello."""
    _run(ctx, lambda r, m: m.wave(arm, reps))


@main.command()
@click.pass_context
def view(ctx):
    """Open the simulator window and hold the zero pose until you close it."""
    ctx.obj["hold"] = True
    _run(ctx, lambda r, m: None)


@main.command()
@click.argument("name")
@click.argument("degrees", type=float)
@click.option("--dur", default=1.0, show_default=True, help="Seconds to get there.")
@click.pass_context
def joint(ctx, name: str, degrees: float, dur: float):
    """Move one joint, e.g. `r1 joint R_ELBOW -30` or `r1 joint 25 -30`."""
    try:
        jid = JointId(int(name)) if name.isdigit() else JointId[name.upper()]
    except (KeyError, ValueError):
        click.echo(f"Unknown joint '{name}'. See `r1 joints`.", err=True)
        sys.exit(1)
    _run(ctx, lambda r, m: r.move_to_pose({jid: math.radians(degrees)}, duration=dur))


@main.command()
@click.pass_context
def state(ctx):
    """Print every joint's position, velocity and torque."""
    def show(r, m):
        time.sleep(0.3)
        s = r.get_state()
        click.echo(f"{'Joint':<18}{'Pos °':>9}{'Vel °/s':>10}{'Torque Nm':>11}")
        for jid, js in s.joints.items():
            click.echo(f"{jid.name:<18}{math.degrees(js.position):>9.1f}"
                       f"{math.degrees(js.velocity):>10.1f}{js.torque:>11.2f}")
        click.echo(f"IMU rpy (deg): {tuple(round(math.degrees(v), 1) for v in s.imu.rpy)}")
    ctx.obj["hold"] = False
    _run(ctx, show)


@main.command()
def joints():
    """List every joint: motor slot, limits, torque, default gains."""
    click.echo(f"{'Slot':<5}{'Name':<18}{'Min °':>8}{'Max °':>8}{'Nm':>6}{'kp':>6}{'kd':>5}  In sim")
    for jid, spec in JOINT_SPECS.items():
        click.echo(f"{jid.value:<5}{jid.name:<18}{math.degrees(spec.lower):>8.1f}{math.degrees(spec.upper):>8.1f}"
                   f"{spec.max_torque:>6.0f}{spec.kp:>6.0f}{spec.kd:>5.1f}  {'yes' if jid in SIM_JOINTS else 'no (real only)'}")


if __name__ == "__main__":
    main()
