"""
Fake R1 for rehearsing the real-robot connection without hardware.

It speaks the robot's DDS protocol (rt/lowstate out, rt/lowcmd in, same messages, CRC and
motor slots as the R1) on your PC's loopback interface, with MuJoCo physics behind it.
So "--mode real" and the web app's real-robot backend run their actual hardware code
against it.

    python tools/fake_robot.py                 # headless
    python tools/fake_robot.py --viewer        # with the MuJoCo window
    python tools/fake_robot.py --heat L_KNEE   # left knee warms up to 85°C over a minute (rehearse the warnings)
    python tools/fake_robot.py --walking       # as if Unitree's walking controller were running

then, in another terminal:
    r1-web --fake-robot          → Robot tab → "Real robot: joint control", interface: lo
                                   (with --walking: "Real robot: walking")
    r1 --mode real --iface lo state   (add R1_FAKE_ROBOT=1, see RealRobot.release_mode)

With --walking it also answers the robot's services the way the real one does, using the
simulator's stand-ins (simulator/pretend.py): walking ("sport"), the robot's own arm moves
("arm"), the voice and lights ("voice", printed here), and the arm SDK (rt/arm_sdk).
What it does NOT fake: Unitree's motion switcher.
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent.parent), str(Path(__file__).resolve().parent.parent / "src")]

from r1.arm_actions import ERRORS as ARM_ERRORS  # noqa: E402
from r1.joints import ARM_SDK_JOINTS, SIM_JOINTS, JointId  # noqa: E402
from r1.state import JointCommand, RobotCommand  # noqa: E402
from simulator.mujoco_robot import FSM_GET_UP, FSM_STAND, MujocoRobot   # noqa: E402

STATE_HZ = 500
MODE_MACHINE = 7   # any value; real code just echoes it back
ARM_CODES = {msg: code for code, msg in ARM_ERRORS.items()}


def start_services(sim: MujocoRobot) -> None:
    """RPC services of the walking robot, answered by the simulator's stand-ins."""
    from unitree_sdk2py.rpc.server import Server

    from simulator.pretend import SHAKE_HAND_ID, SimArmActions, SimLoco

    arms = SimArmActions(sim)
    loco = SimLoco(sim, arms)

    def handler(fn, err_code=3204):
        """JSON parameter in → fn(dict) → (code, reply). A refusal becomes the robot's error code."""
        def h(parameter: str):
            try:
                out = fn(json.loads(parameter or "{}"))
            except RuntimeError as e:
                print(f"  refused: {e}")
                return ARM_CODES.get(str(e), err_code), ""
            return 0, "" if out is None else json.dumps(out)
        return h

    def serve(name: str, handlers: dict) -> Server:
        s = Server(name)
        for api, fn in handlers.items():
            s._RegistHandler(api, fn, False)
        s._SetApiVersion("1.0.0.0")
        s.Start(False)
        return s

    def task(p):
        tid = int(p["data"])
        if tid == 0:
            loco.wave_hand()
        elif tid in (2, 3):   # offer the hand / withdraw it
            arms.run(SHAKE_HAND_ID) if tid == 2 else arms.release()

    def set_fsm(p):
        sim.set_fsm(int(p["data"]))
        if sim.fsm == FSM_GET_UP:   # the get-up move ends standing
            threading.Timer(1.5, sim.set_fsm, (FSM_STAND,)).start()

    def say(p):
        print(f"  robot says: {p.get('text')!r}")

    voice = {"volume": 70}
    serve("sport", {
        7001: handler(lambda p: {"data": sim.fsm}),
        7002: handler(lambda p: {"data": 0}),
        7101: handler(set_fsm),
        7105: handler(lambda p: loco.move(*p["velocity"])),
        7106: handler(task),
        7107: handler(lambda p: print(f"  speed mode {p['data']}")),
    })
    serve("arm", {
        7106: handler(lambda p: arms.run(p["action_id"])),
        7107: handler(lambda p: list(arms.list())),
        7108: handler(lambda p: arms.run_recorded(p["action_name"])),
        7113: handler(lambda p: arms.stop_recorded()),
    })
    serve("voice", {
        1001: handler(say),
        1003: handler(lambda p: print(f"  playing sound piece of stream {p.get('stream_id')}")),
        1004: handler(lambda p: print("  sound stopped")),
        1005: handler(lambda p: voice),
        1006: handler(lambda p: voice.update(volume=int(p["volume"])) or print(f"  volume {p['volume']}%")),
        1010: handler(lambda p: print(f"  lights R{p['R']} G{p['G']} B{p['B']}")),
    })


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    p.add_argument("--iface", default="lo")
    p.add_argument("--viewer", action="store_true")
    p.add_argument("--walking", action="store_true", help="act as if Unitree's walking controller were running")
    p.add_argument("--heat", action="append", default=[], metavar="JOINT",
                   help="make this motor heat up from 40 to 85°C over a minute (repeatable)")
    a = p.parse_args()

    from unitree_sdk2py.core.channel import ChannelFactoryInitialize, ChannelPublisher, ChannelSubscriber
    from unitree_sdk2py.idl.default import unitree_hg_msg_dds__LowState_
    from unitree_sdk2py.idl.unitree_hg.msg.dds_ import LowCmd_, LowState_
    from unitree_sdk2py.utils.crc import CRC

    ChannelFactoryInitialize(0, a.iface)
    # Joint control: pinned, like a robot on its gantry. Walking: the stand-in controller has the legs.
    sim = MujocoRobot(viewer=a.viewer, fixed_base=True, walking=a.walking)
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

    def on_arm_sdk(msg: LowCmd_) -> None:
        # The blend weight rides in mode_pr (0-100). The stand-in ramps toward it at its own pace.
        if msg.crc != crc.Crc(msg):
            stats["bad_crc"] += 1
            return
        stats["cmds"] += 1
        weight = msg.mode_pr / 100
        if weight > 0 and not sim.engaged:
            sim.engage()
        sim._weight_goal = weight
        if weight > 0:
            sim.send_command(RobotCommand({j: JointCommand(msg.motor_cmd[j].q, msg.motor_cmd[j].dq, msg.motor_cmd[j].tau,
                                                           msg.motor_cmd[j].kp, msg.motor_cmd[j].kd)
                                           for j in ARM_SDK_JOINTS}))

    if a.walking:
        sub = ChannelSubscriber("rt/arm_sdk", LowCmd_)
        sub.Init(on_arm_sdk, 10)
        start_services(sim)
    else:
        sub = ChannelSubscriber("rt/lowcmd", LowCmd_)
        sub.Init(on_cmd, 10)
    pub = ChannelPublisher("rt/lowstate", LowState_)
    pub.Init()

    msg = unitree_hg_msg_dds__LowState_()
    msg.mode_machine = MODE_MACHINE
    print(f"Fake R1 running on '{a.iface}'{' with the walking controller' if a.walking else ''}. Ctrl+C to stop.")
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
                topic = "arm_sdk" if a.walking else "lowcmd"
                print(f"  {topic} received: {stats['cmds']}  bad CRC: {stats['bad_crc']}")
                last_print = time.time()
            t_next += 1 / STATE_HZ
            time.sleep(max(0.0, t_next - time.perf_counter()))
    except KeyboardInterrupt:
        pass
    finally:
        sim.disconnect()


if __name__ == "__main__":
    main()
