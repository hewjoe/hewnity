"""Root pytest configuration.

The ROS lanes import `rclpy`, which exists only in the pixi environment and in the ROS
Docker image (HEW-ADR-0004). Without it their tests are not collected, so `just check`
runs anywhere. A run that skipped them says nothing about ROS 2.
"""

import importlib.util

# Keep in step with ROS_LANES in tools/check_boundaries.py.
ROS_LANES = ("provider-ros2", "sim", "hw-mrlcomm")

collect_ignore: list[str] = (
    [] if importlib.util.find_spec("rclpy") else [f"packages/{lane}" for lane in ROS_LANES]
)
