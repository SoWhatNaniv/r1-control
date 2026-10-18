"""Built-in gestures. Delete a block to remove its button; edit it to change the motion."""
from r1.gestures import gesture


@gesture(label="Wave", category="Arms", params={"arm": ["right", "left"], "reps": (1, 10, 3)})
def wave(robot, motion, arm="right", reps=3):
    """Raise a hand and wave."""
    motion.wave(arm, int(reps))


@gesture(label="Raise arms", category="Arms")
def raise_arms(robot, motion):
    motion.raise_arms()
    robot.wait(1.0)
    motion.home(1.0)


@gesture(label="T-pose", category="Arms")
def t_pose(robot, motion):
    motion.t_pose()
    robot.wait(1.0)
    motion.home(1.0)


@gesture(label="Flex", category="Arms")
def flex(robot, motion):
    """Double-biceps pose."""
    motion.flex()
    robot.wait(1.0)
    motion.home(1.0)


@gesture(label="Clap", category="Arms", params={"reps": (1, 10, 4)})
def clap(robot, motion, reps=4):
    motion.clap(int(reps))


@gesture(label="Point", category="Arms", params={"direction_deg": (-90, 90, 30), "arm": ["right", "left"]})
def point(robot, motion, direction_deg=30, arm="right"):
    """Turn toward a direction (positive = left) and point."""
    motion.point(float(direction_deg), arm)
    robot.wait(1.5)
    motion.home(1.2)


@gesture(label="Look around", category="Body", params={"angle_deg": (10, 90, 45)})
def look_around(robot, motion, angle_deg=45):
    motion.look_around(float(angle_deg))


@gesture(label="Lean", category="Body", params={"angle_deg": (5, 30, 20)})
def lean(robot, motion, angle_deg=20):
    motion.lean(float(angle_deg))


@gesture(label="Nod", category="Body")
def nod(robot, motion):
    """Head only moves on the real robot (the sim model has no head joints)."""
    motion.nod()


@gesture(label="March", category="Legs", params={"steps": (2, 20, 4)})
def march(robot, motion, steps=4):
    """Knee lifts. Only with the pelvis pinned (sim) or the robot on a gantry."""
    motion.march(int(steps))


@gesture(label="Dance", category="Fun", params={"beats": (2, 32, 8)})
def dance(robot, motion, beats=8):
    motion.dance(int(beats))


@gesture(label="Demo (everything)", category="Fun")
def demo(robot, motion):
    motion.demo()


@gesture(label="Home", category="Basics")
def home(robot, motion):
    """Every joint back to zero."""
    motion.home(1.5)
