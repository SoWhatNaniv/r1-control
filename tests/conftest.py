"""Shared fixtures."""
import pytest

from r1 import MotionController, SimRobot


@pytest.fixture
def sim_robot():
    robot = SimRobot()
    robot.connect()
    yield robot
    robot.disconnect()


@pytest.fixture
def motion(sim_robot):
    return MotionController(sim_robot)


@pytest.fixture
def mj_robot():
    """Official R1 model in MuJoCo, headless and stepped manually (fast, deterministic)."""
    from simulator.mujoco_robot import MujocoRobot
    return MujocoRobot(viewer=False)
