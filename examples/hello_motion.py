"""Small test motion for Reachy Mini (head tilt, antenna wiggle). Needs the robot daemon running
and Max stopped: .venv/bin/reachy-mini-daemon, then python examples/hello_motion.py."""
import numpy as np

from reachy_mini import ReachyMini
from reachy_mini.utils import create_head_pose

with ReachyMini() as mini:
    print("Status:", mini.client.get_status().backend_status.motor_control_mode)

    # Tilt head and raise antennas
    mini.goto_target(
        head=create_head_pose(z=10, roll=15, degrees=True, mm=True),
        antennas=np.deg2rad([45, 45]),
        duration=1.0,
        method="minjerk",
    )
    # Look the other way
    mini.goto_target(
        head=create_head_pose(z=10, roll=-15, degrees=True, mm=True),
        antennas=np.deg2rad([-45, -45]),
        duration=1.0,
    )
    # Wiggle antennas
    for _ in range(2):
        mini.goto_target(antennas=[0.5, -0.5], duration=0.3)
        mini.goto_target(antennas=[-0.5, 0.5], duration=0.3)

    # Back to neutral
    mini.goto_target(head=create_head_pose(), antennas=[0, 0], duration=1.0)
    print("Done!")
