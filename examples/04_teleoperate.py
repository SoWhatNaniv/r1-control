"""
Example 04: Keyboard teleoperation
==================================
Drive the joints live from the keyboard while watching the 3D window.
Keep THIS TERMINAL focused (keys are read here, not in the 3D window).

    q/a  right shoulder pitch     w/s  right shoulder roll    e/d  right elbow
    y/h  left shoulder pitch      u/j  left shoulder roll     i/k  left elbow
    z/x  waist yaw                c/v  waist roll
    space  home                   ESC  quit

    python examples/04_teleoperate.py
"""
import math
import time

from app.keys import KeyReader
from r1 import JointId as J, make_robot

STEP = math.radians(5)
BINDINGS = {
    "q": (J.R_SHOULDER_PITCH, -1), "a": (J.R_SHOULDER_PITCH, +1),
    "w": (J.R_SHOULDER_ROLL, -1),  "s": (J.R_SHOULDER_ROLL, +1),
    "e": (J.R_ELBOW, -1),          "d": (J.R_ELBOW, +1),
    "y": (J.L_SHOULDER_PITCH, -1), "h": (J.L_SHOULDER_PITCH, +1),
    "u": (J.L_SHOULDER_ROLL, +1),  "j": (J.L_SHOULDER_ROLL, -1),
    "i": (J.L_ELBOW, -1),          "k": (J.L_ELBOW, +1),
    "z": (J.WAIST_YAW, +1),        "x": (J.WAIST_YAW, -1),
    "c": (J.WAIST_ROLL, +1),       "v": (J.WAIST_ROLL, -1),
}


def main():
    print(__doc__)
    with make_robot("mujoco") as robot, KeyReader() as keys:
        while robot.viewer_open():
            k = keys.get()
            if k == "\x1b":
                break
            if k == " ":
                robot.home(duration=1.0)
            elif k in BINDINGS:
                jid, sign = BINDINGS[k]
                current = robot.targets()[jid].position
                robot.set_joint(jid, current + sign * STEP)
                print(f"\r{jid.name:<18} {math.degrees(robot.targets()[jid].position):+6.1f}°   ", end="", flush=True)
            time.sleep(0.01)
    print("\nBye!")


if __name__ == "__main__":
    main()
