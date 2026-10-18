"""
Example 01: Hello Robot
=======================
Opens the 3D simulator, waves, then runs every gesture.

    python examples/01_hello_robot.py

Mouse in the window: left-drag rotates, right-drag pans, scroll zooms.
"""
import time

from r1 import MotionController, make_robot


def main():
    # "mujoco" = 3D simulator. Change to make_robot("real", interface="eth0") for the robot.
    with make_robot("mujoco") as robot:
        time.sleep(1.0)
        motion = MotionController(robot)

        print("Hello! Waving...")
        motion.wave("right")

        print("Now every gesture:")
        motion.demo()

        print("Done. Close the window to exit.")
        robot.wait_for_viewer_close()


if __name__ == "__main__":
    main()
