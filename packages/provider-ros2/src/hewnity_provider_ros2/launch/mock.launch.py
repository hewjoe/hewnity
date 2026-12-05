"""Bring up the mock target: a controller manager on mock hardware, with nothing armed.

Run it with the files that `hewnity_provider_ros2.mock.write_mock_config` writes:

    ros2 launch mock.launch.py description:=robot.urdf controllers:=controllers.yaml \
        trajectory_controllers:=head_trajectory_controller,leftArm_trajectory_controller

Hardware components start `inactive` (set in the controller file). The joint state
broadcaster is started; the trajectory controllers are loaded and left inactive, so
nothing can move until a provider arms an assembly.
"""

from pathlib import Path

from launch import LaunchContext, LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction, RegisterEventHandler
from launch.event_handlers import OnProcessExit
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def _nodes(context: LaunchContext) -> list[Node | RegisterEventHandler]:
    description = Path(LaunchConfiguration("description").perform(context)).read_text("utf-8")
    controllers = LaunchConfiguration("controllers").perform(context)
    trajectory = LaunchConfiguration("trajectory_controllers").perform(context).split(",")

    joint_states = Node(
        package="controller_manager",
        executable="spawner",
        arguments=["joint_state_broadcaster", "--param-file", controllers],
        output="screen",
    )
    trajectories = Node(
        package="controller_manager",
        executable="spawner",
        arguments=[*trajectory, "--inactive", "--param-file", controllers],
        output="screen",
    )
    return [
        Node(
            package="robot_state_publisher",
            executable="robot_state_publisher",
            parameters=[{"robot_description": description}],
            output="screen",
        ),
        Node(
            package="controller_manager",
            executable="ros2_control_node",
            parameters=[controllers],
            output="screen",
        ),
        joint_states,
        # One spawner after the other, as the ros2_control examples do. The second still
        # spends about three seconds finding the controller manager in roughly one start
        # in four (macOS, discovery limited to the host). The cause is not established.
        RegisterEventHandler(OnProcessExit(target_action=joint_states, on_exit=[trajectories])),
    ]


def generate_launch_description() -> LaunchDescription:
    return LaunchDescription(
        [
            DeclareLaunchArgument("description", description="Path to the robot URDF."),
            DeclareLaunchArgument(
                "controllers", description="Path to the controller parameter file."
            ),
            DeclareLaunchArgument(
                "trajectory_controllers",
                description="Comma-separated trajectory controllers to load, inactive.",
            ),
            OpaqueFunction(function=_nodes),
        ]
    )
