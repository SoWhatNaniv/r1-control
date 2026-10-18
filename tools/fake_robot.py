"""
Fake R1 for rehearsing the real-robot connection without hardware.

It speaks the robot's DDS protocol (rt/lowstate out, rt/lowcmd in, same messages, CRC and
motor slots as the R1) on your PC's loopback interface, with MuJoCo physics behind it.
So "--mode real" and the web app's real-robot backend run their actual hardware code
against it.

    python tools/fake_robot.py                 # headless
    python tools/fake_robot.py --viewer        # with the MuJoCo window
    python tools/fake_robot.py --heat L_KNEE   # left knee warms up to 85°C over a minute (rehearse the warnings)

then, in another terminal:
    r1-web --fake-robot          → Robot tab → "Real robot: joint control", interface: lo
    r1 --mode real --iface lo state   (add R1_FAKE_ROBOT=1, see RealRobot.release_mode)

What it does NOT fake: Unitree's motion-switcher and walking (LocoClient) services.
"""
from __future__ import annotations

import argparse
import sys
import threading
import time
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent.parent), str(Path(__file__).resolve().parent.parent / "src")]

from r1.joints import SIM_JOINTS, JointId  # noqa: E402
from r1.state import JointCommand, RobotCommand  # noqa: E402
from simulator.mujoco_robot import MujocoRobot   # noqa: E402

STATE_HZ = 500
MODE_MACHINE = 7   # any value; real code just echoes it back


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    p.add_argument("--iface", default="lo")
    p.add_argument("--viewer", action="store_true")
    p.add_argument("--heat", action="append", default=[], metavar="JOINT",
                   help="make this motor heat up from 40 to 85°C over a minute (repeatable)")
    a = p.parse_args()

    from unitree_sdk2py.core.channel import ChannelFactoryInitialize, ChannelPublisher, ChannelSubscriber
    from unitree_sdk2py.idl.default import unitree_hg_msg_dds__LowState_
    from unitree_sdk2py.idl.unitree_hg.msg.dds_ import LowCmd_, LowState_
    from unitree_sdk2py.utils.crc import CRC

    ChannelFactoryInitialize(0, a.iface)
    sim = MujocoRobot(viewer=a.viewer, fixed_base=True)   # pinned, like a robot on its gantry
    sim.connect()
    crc = CRC()
    stats = {"cmds": 0, "bad_crc": 0}

    def on_cmd(msg: LowCmd_) -> None:
        if msg.crc != crc.Crc(msg):
            stats["bad_crc"] += 1
            return
        stats["cmds"] += 1
        cmd = RobotCommand()
        for jid in SIM_JOINTS:
            mc = msg.motor_cmd[jid]
            if mc.mode == 1:
                cmd.joints[jid] = JointCommand(position=mc.q, velocity=mc.dq, torque=mc.tau, kp=mc.kp, kd=mc.kd)
        sim.send_command(cmd)

    sub = ChannelSubscriber("rt/lowcmd", LowCmd_)
    sub.Init(on_cmd, 10)
    pub = ChannelPublisher("rt/lowstate", LowState_)
    pub.Init()

    msg = unitree_hg_msg_dds__LowState_()
    msg.mode_machine = MODE_MACHINE
    print(f"Fake R1 running on '{a.iface}'. Ctrl+C to stop.")
    t_next, last_print = time.perf_counter(), time.time()
    t0 = time.time()
    heating = {JointId[n.upper()] for n in a.heat}
    try:
        while True:
            s = sim.get_state()
            for jid in SIM_JOINTS:
                js, ms = s.joints[jid], msg.motor_state[jid]
                ms.q, ms.dq, ms.tau_est = js.position, js.velocity, js.torque
                ms.temperature = [min(85, 40 + int(time.time() - t0) * 45 // 60) if jid in heating else 38] * 2
            msg.imu_state.quaternion = list(s.imu.quaternion)
            msg.imu_state.rpy = list(s.imu.rpy)
            msg.imu_state.gyroscope = list(s.imu.gyroscope)
            msg.imu_state.accelerometer = list(s.imu.accelerometer)
            msg.tick = (msg.tick + 1) & 0xFFFFFFFF
            msg.crc = crc.Crc(msg)
            pub.Write(msg)
            if time.time() - last_print > 5:
                print(f"  lowcmd received: {stats['cmds']}  bad CRC: {stats['bad_crc']}")
                last_print = time.time()
            t_next += 1 / STATE_HZ
            time.sleep(max(0.0, t_next - time.perf_counter()))
    except KeyboardInterrupt:
        pass
    finally:
        sim.disconnect()


if __name__ == "__main__":
    main()
