"""
Example 03: Real physics (unpinned robot)
=========================================
By default the simulator pins the pelvis in place so the robot can't fall. Here we
unpin it. The R1 starts standing on the floor and holds every joint stiff with PD
control, yet it topples within a couple of seconds: a biped needs an active balance
controller, not just stiff joints. That's what Unitree's built-in controller (used in
example 05) or a trained RL policy does on the real robot.

This is also why RealRobot warns you: low-level control switches that controller off.

    python examples/03_gravity.py
"""
import math
import time

from r1 import make_robot


def main():
    with make_robot("mujoco", fixed_base=False) as robot:
        t0 = time.time()
        while robot.viewer_open() and time.time() - t0 < 6:
            roll, pitch, _ = robot.get_state().imu.rpy
            print(f"\r  t={time.time() - t0:3.1f}s  body tilt: roll {math.degrees(roll):+6.1f}°"
                  f"  pitch {math.degrees(pitch):+6.1f}°", end="", flush=True)
            time.sleep(0.1)
        print("\nIt fell: stiff joints alone can't balance a biped.")
        print("Close the window to exit.")
        robot.wait_for_viewer_close()


if __name__ == "__main__":
    main()
