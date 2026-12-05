"""The mock target: ros2_control configuration for a set of joints, on mock hardware.

`write_mock_config` writes a robot description and a controller configuration that
`launch/mock.launch.py` brings up: one `mock_components/GenericSystem` hardware component
and one joint trajectory controller per assembly, plus a joint state broadcaster.

Mock hardware copies each commanded position to the joint's state. Nothing here models
physics or timing, so every value read from this graph is simulated (HEW-ADR-0007).

This is a small description for tests and demos. Generating one from a profile belongs to
the profiles lane.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import quoteattr

from .config import JointConfig, group_by_assembly, hardware_component, trajectory_controller

MOCK_LAUNCH_FILE = Path(__file__).parent / "launch" / "mock.launch.py"
JOINT_STATE_BROADCASTER = "joint_state_broadcaster"
_UPDATE_RATE_HZ = 100


@dataclass(frozen=True)
class MockConfig:
    """The files `launch/mock.launch.py` needs, and the controllers it should load."""

    description: Path
    controllers: Path
    trajectory_controllers: tuple[str, ...]

    def launch_arguments(self) -> tuple[str, ...]:
        """The `name:=value` arguments for `ros2 launch`."""
        return (
            f"description:={self.description}",
            f"controllers:={self.controllers}",
            f"trajectory_controllers:={','.join(self.trajectory_controllers)}",
        )


def _initial(joint: JointConfig) -> float:
    """Where a mock joint starts: zero, or the nearest limit when zero is out of range."""
    return min(max(0.0, joint.lower), joint.upper)


def mock_description(robot_id: str, joints: Sequence[JointConfig]) -> str:
    """Return a URDF with one mock hardware component per assembly.

    The kinematics are a placeholder: every joint hangs off one base link. Joint limits are
    written into the URDF, but the controller manager does not enforce them by default;
    the provider refuses a target outside them before it sends anything.
    """
    lines = [
        '<?xml version="1.0"?>',
        f"<robot name={quoteattr(robot_id)}>",
        '  <link name="base"/>',
    ]
    for joint in joints:
        link = quoteattr(f"{joint.name}_link")
        lines += [
            f"  <link name={link}/>",
            f'  <joint name={quoteattr(joint.name)} type="revolute">',
            f'    <parent link="base"/><child link={link}/><axis xyz="0 0 1"/>',
            f'    <limit lower="{joint.lower}" upper="{joint.upper}" '
            f'velocity="{joint.max_speed}" effort="1.0"/>',
            "  </joint>",
        ]
    for assembly, members in group_by_assembly(joints).items():
        lines += [
            f'  <ros2_control name={quoteattr(hardware_component(assembly))} type="system">',
            "    <hardware><plugin>mock_components/GenericSystem</plugin></hardware>",
        ]
        for joint in members:
            lines += [
                f"    <joint name={quoteattr(joint.name)}>",
                '      <command_interface name="position"/>',
                '      <state_interface name="position">',
                f'        <param name="initial_value">{_initial(joint)}</param>',
                "      </state_interface>",
                "    </joint>",
            ]
        lines.append("  </ros2_control>")
    lines.append("</robot>")
    return "\n".join(lines) + "\n"


def mock_controllers(joints: Sequence[JointConfig]) -> str:
    """Return the controller manager and controller parameters, as ROS 2 parameter YAML.

    Hardware components start `inactive`, which is disarmed: observable, and no trajectory
    controller can be activated on them. Trajectory controllers are loaded but not started.
    """
    assemblies = group_by_assembly(joints)
    components = ", ".join(hardware_component(assembly) for assembly in assemblies)
    lines = [
        "controller_manager:",
        "  ros__parameters:",
        f"    update_rate: {_UPDATE_RATE_HZ}",
        "    hardware_components_initial_state:",
        f"      inactive: [{components}]",
        f"    {JOINT_STATE_BROADCASTER}:",
        "      type: joint_state_broadcaster/JointStateBroadcaster",
    ]
    for assembly in assemblies:
        lines += [
            f"    {trajectory_controller(assembly)}:",
            "      type: joint_trajectory_controller/JointTrajectoryController",
        ]
    for assembly, members in assemblies.items():
        names = ", ".join(joint.name for joint in members)
        lines += [
            "",
            f"{trajectory_controller(assembly)}:",
            "  ros__parameters:",
            f"    joints: [{names}]",
            "    command_interfaces: [position]",
            "    state_interfaces: [position]",
            # A move may name some of an assembly's joints; the rest hold their position.
            "    allow_partial_joints_goal: true",
        ]
    return "\n".join(lines) + "\n"


def write_mock_config(directory: Path, robot_id: str, joints: Sequence[JointConfig]) -> MockConfig:
    """Write the description and controller files into `directory` and say where they are."""
    directory.mkdir(parents=True, exist_ok=True)
    description = directory / "robot.urdf"
    controllers = directory / "controllers.yaml"
    description.write_text(mock_description(robot_id, joints), encoding="utf-8")
    controllers.write_text(mock_controllers(joints), encoding="utf-8")
    return MockConfig(
        description=description,
        controllers=controllers,
        trajectory_controllers=tuple(
            trajectory_controller(assembly) for assembly in group_by_assembly(joints)
        ),
    )
