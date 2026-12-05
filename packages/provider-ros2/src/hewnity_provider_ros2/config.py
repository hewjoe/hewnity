"""What the provider is told about the robot, and the ROS 2 names that follow from it.

Naming rule (HEW-ADR-0003, item 4): one hardware component and one trajectory
controller per assembly.

| Hewnity               | ROS 2                                                        |
|-----------------------|--------------------------------------------------------------|
| assembly `head`       | hardware component `head`                                    |
|                       | controller `head_trajectory_controller`                      |
|                       | action `/head_trajectory_controller/follow_joint_trajectory` |
| joint `head.rothead`  | joint `head.rothead`, interface `head.rothead/position`      |

Joint names are not mapped. The dot in a contract joint name is accepted by the URDF
parser, robot_state_publisher, ros2_control, and the joint trajectory controller, including
its per-joint parameters (`constraints.head.rothead.goal`). Checked on ros2_control 4.49.0.
"""

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from hewnity_contracts import assembly_of

CONTROLLER_MANAGER = "/controller_manager"
JOINT_STATES_TOPIC = "/joint_states"

# The same shape as `hewnity_contracts.JointName`. Kept as a pattern so this module stays plain.
_JOINT_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,62}\.[A-Za-z][A-Za-z0-9_]{0,62}$")


@dataclass(frozen=True)
class JointConfig:
    """One joint the provider may move. Positions are radians; speed is radians per second."""

    name: str
    lower: float
    upper: float
    max_speed: float = 1.0

    def __post_init__(self) -> None:
        if not _JOINT_NAME.match(self.name):
            raise ValueError(f"'{self.name}' is not a joint name of the form assembly.joint")
        if not (math.isfinite(self.lower) and math.isfinite(self.upper)):
            raise ValueError(f"{self.name}: limits must be finite")
        if self.lower > self.upper:
            raise ValueError(f"{self.name}: the lower limit is above the upper limit")
        if not (math.isfinite(self.max_speed) and self.max_speed > 0):
            raise ValueError(f"{self.name}: max_speed must be positive")

    @property
    def assembly(self) -> str:
        return assembly_of(self.name)


@dataclass(frozen=True)
class Timing:
    """Time limits, in seconds. The defaults suit a controller manager running at 100 Hz."""

    connect_timeout: float = 15.0  # how long `start` waits for the graph to be complete
    call_timeout: float = 5.0  # one service call or goal request
    liveness_timeout: float = 1.0  # silence on /joint_states that counts as a lost connection
    progress_period: float = 0.5  # time between `running` progress events
    settle_timeout: float = 1.0  # how long a final event waits for the joints to stop
    settle_tolerance: float = 1e-9  # radians between two samples that still counts as stopped


def group_by_assembly(joints: Sequence[JointConfig]) -> Mapping[str, tuple[JointConfig, ...]]:
    """Group joints by assembly, keeping the order in which assemblies and joints first appear."""
    grouped: dict[str, tuple[JointConfig, ...]] = {}
    for joint in joints:
        grouped[joint.assembly] = (*grouped.get(joint.assembly, ()), joint)
    return grouped


def hardware_component(assembly: str) -> str:
    """The ros2_control hardware component that is one assembly."""
    return assembly


def trajectory_controller(assembly: str) -> str:
    """The joint trajectory controller that owns one assembly's command interfaces."""
    return f"{assembly}_trajectory_controller"


def trajectory_action(assembly: str) -> str:
    """The FollowJointTrajectory action of one assembly's controller."""
    return f"/{trajectory_controller(assembly)}/follow_joint_trajectory"


def position_interface(joint: str) -> str:
    """The ros2_control interface name for a joint's position."""
    return f"{joint}/position"
