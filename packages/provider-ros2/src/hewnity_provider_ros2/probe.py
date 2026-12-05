"""A minimal node: say which joints it hears on `/joint_states`, as one line of JSON.

It answers two questions at once. Is a graph up and publishing joint states? And does
this package, which is installed as plain Python and is not an ament package, run as a
ROS 2 node, both from the command line and from a launch file (HEW-ADR-0005)?

    python -m hewnity_provider_ros2.probe --ros-args -r __node:=check -p wait_seconds:=5.0

It prints names only, never positions: a bare number would not say whether it was
measured or simulated. Exit code 0 when a joint state arrived, 1 when none did in time.
"""

import json
import sys
import time
from typing import Any

import rclpy
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import JointState

from .config import JOINT_STATES_TOPIC


def main() -> int:
    rclpy.init(args=sys.argv)
    node = rclpy.create_node("hewnity_probe")
    parameter = node.declare_parameter("wait_seconds", 5.0)
    wait_seconds = float(parameter.get_parameter_value().double_value)
    heard: list[Any] = []
    node.create_subscription(JointState, JOINT_STATES_TOPIC, heard.append, qos_profile_sensor_data)
    deadline = time.monotonic() + wait_seconds
    while not heard and time.monotonic() < deadline:
        rclpy.spin_once(node, timeout_sec=0.1)
    report = {
        "node": node.get_fully_qualified_name(),
        "wait_seconds": wait_seconds,
        "joints": sorted(heard[0].name) if heard else None,
    }
    sys.stdout.write(json.dumps(report) + "\n")
    sys.stdout.flush()
    node.destroy_node()
    rclpy.shutdown()
    return 0 if heard else 1


if __name__ == "__main__":
    raise SystemExit(main())
