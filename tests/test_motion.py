"""Every gesture runs to completion and ends where it should (lightweight sim, real time)."""
import math
import time

import pytest

from r1 import JointId


@pytest.mark.parametrize("gesture", [
    lambda m: m.wave("right", 1), lambda m: m.wave("left", 1), lambda m: m.clap(1),
    lambda m: m.march(2), lambda m: m.dance(2), lambda m: m.look_around(), lambda m: m.lean(),
], ids=["wave_r", "wave_l", "clap", "march", "dance", "look_around", "lean"])
def test_gesture_returns_home(sim_robot, motion, gesture):
    gesture(motion)
    time.sleep(0.6)
    for jid, js in sim_robot.get_state().joints.items():
        assert abs(js.position) < math.radians(8), f"{jid.name} at {math.degrees(js.position):.1f}°"


def test_raise_arms_reaches_up(sim_robot, motion):
    motion.raise_arms(duration=0.5)
    time.sleep(0.8)
    assert sim_robot.get_state().joints[JointId.R_SHOULDER_PITCH].position < math.radians(-150)


def test_wave_rejects_bad_arm(motion):
    with pytest.raises(ValueError):
        motion.wave("middle")
