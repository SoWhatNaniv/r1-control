"""
Example 02: Joint-level control
===============================
How to drive individual motors and read them back. This is the level you'll use
to write your own movements.

    python examples/02_joint_control.py
"""
import math
import time

from r1 import JointId, make_robot


def main():
    with make_robot("mujoco") as robot:
        time.sleep(1.0)

        # 1. Smooth move to a target (blocks until done). Angles are radians.
        robot.move_to_pose({
            JointId.R_SHOULDER_PITCH: math.radians(-90),   # arm forward
            JointId.R_ELBOW:          math.radians(90),    # +90° = straight (0 = bent 90°)
        }, duration=1.5)

        # 2. Read the state back
        s = robot.get_state()
        print(f"Right shoulder pitch: {math.degrees(s.joints[JointId.R_SHOULDER_PITCH].position):.1f}°")
        print(f"Torque it takes to hold the arm up: {s.joints[JointId.R_SHOULDER_PITCH].torque:.1f} Nm")

        # 3. Stream your own trajectory: draw circles with the hand
        print("Drawing circles...")
        t0 = time.time()
        while time.time() - t0 < 6:
            t = time.time() - t0
            robot.set_joints({
                JointId.R_SHOULDER_PITCH: math.radians(-90 + 20 * math.sin(2 * math.pi * 0.5 * t)),
                JointId.R_SHOULDER_ROLL:  math.radians(-20 + 20 * math.cos(2 * math.pi * 0.5 * t)),
            })
            time.sleep(0.01)   # 100 Hz command stream

        # 4. Softer joint: lower kp means a weaker "spring"
        robot.home(duration=1.5)
        print("Soft arm (kp=10): watch it sag under gravity")
        robot.set_joint(JointId.L_SHOULDER_PITCH, math.radians(-90), kp=10, kd=1)
        time.sleep(3)
        robot.home(duration=1.5)

        print("Done. Close the window to exit.")
        robot.wait_for_viewer_close()


if __name__ == "__main__":
    main()
