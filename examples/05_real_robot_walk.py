"""
Example 05: Walking on the REAL robot (high-level API)
======================================================
Walking needs a balance controller. Unitree ships one on the robot, exposed through
LocoClient. This example uses it. It does NOT run in the simulator.

Safety: clear space around the robot, and keep the remote's emergency stop in reach.
Start with the robot hung on its gantry, in stance mode, as Unitree's example says.

    python examples/05_real_robot_walk.py eth0
"""
import sys
import time


def main():
    from unitree_sdk2py.core.channel import ChannelFactoryInitialize
    from unitree_sdk2py.r1.loco.r1_loco_client import LocoClient

    iface = sys.argv[1] if len(sys.argv) > 1 else "eth0"
    input("Clear space around the robot, then press Enter...")
    ChannelFactoryInitialize(0, iface)
    loco = LocoClient()
    loco.SetTimeout(10.0)
    loco.Init()

    loco.Stance();            time.sleep(2)
    loco.Start();             time.sleep(2)   # enter locomotion mode
    input("Locomotion is on. Lower the robot onto its feet, release the gantry, then press Enter...")
    loco.Move(0.3, 0, 0);     time.sleep(3)   # forward 0.3 m/s
    loco.Move(0, 0, 0.5);     time.sleep(3)   # turn left
    loco.StopMove();          time.sleep(1)
    loco.WaveHand();          time.sleep(4)
    loco.Damp()


if __name__ == "__main__":
    main()
