"""
Your own gestures. Copy this pattern, save, then press "Reload" in the web app.

Building blocks:
  robot.move_to_pose({JointId.X: radians, ...}, duration=s)   smooth move, blocks until done
  robot.wait(s)                                               pause (STOP can interrupt it)
  robot.get_state().joints[JointId.X].position                 read a joint
  motion.wave(), motion.home(), ...                           reuse existing gestures
Angles are radians: math.radians(45). Run `r1 joints` to list joint names and limits.
"""
import math

from r1 import JointId as J
from r1.gestures import gesture


@gesture(label="Hello combo", category="Custom", params={"turn_deg": (0, 60, 30)})
def hello_combo(robot, motion, turn_deg=30):
    """Turn toward the visitor, wave, turn back."""
    robot.move_to_pose({J.WAIST_YAW: math.radians(turn_deg)}, duration=1.0)
    motion.wave("right", 2)
    robot.move_to_pose({J.WAIST_YAW: 0.0}, duration=1.0)


@gesture(label="Stretch", category="Custom")
def stretch(robot, motion):
    """Arms up, lean left, lean right, relax."""
    motion.raise_arms(duration=1.2)
    for side in (1, -1):
        robot.move_to_pose({J.WAIST_ROLL: math.radians(20 * side)}, duration=1.0)
        robot.wait(0.5)
    robot.move_to_pose({J.WAIST_ROLL: 0.0}, duration=0.8)
    motion.home(1.2)
