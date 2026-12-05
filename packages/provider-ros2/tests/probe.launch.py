"""Start the probe node from a launch file, with a node name and a parameter set by launch.

The probe lives in a plain Python package, so there is no ament package to name. Launch
runs the environment's interpreter with `-m` and still passes the ROS arguments.
"""

import sys

from launch import LaunchDescription
from launch_ros.actions import Node


def generate_launch_description() -> LaunchDescription:
    return LaunchDescription(
        [
            Node(
                executable=sys.executable,
                arguments=["-m", "hewnity_provider_ros2.probe"],
                name="launched_probe",
                parameters=[{"wait_seconds": 20.0}],
                output="screen",
            )
        ]
    )
