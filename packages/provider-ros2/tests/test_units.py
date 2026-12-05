"""Behaviour that needs no ROS 2 graph: planning, configuration, and the disconnected state."""

import asyncio
import math
import time
from uuid import uuid4
from xml.etree import ElementTree

import pytest
from action_msgs.msg import GoalStatus
from control_msgs.action import FollowJointTrajectory
from hewnity_contracts import (
    ArmState,
    ErrorCode,
    OperationState,
    Provider,
    ProviderError,
    ValueKind,
    state_from_goal_status,
)
from hewnity_provider_ros2 import JointConfig, Ros2Provider, Timing
from hewnity_provider_ros2.config import group_by_assembly, trajectory_action
from hewnity_provider_ros2.mock import mock_controllers, mock_description
from hewnity_provider_ros2.provider import arm_state, failure_code
from hewnity_provider_ros2.trajectory import choose_speed, plan_move
from provider_ros2_support import DOMAIN_ID, JOINTS, ROBOT_ID, move

# Planning


def test_the_farthest_joint_sets_the_duration() -> None:
    plan = plan_move(
        {"head.rothead": 1.0, "head.neck": -0.3}, {"head.rothead": 0.0, "head.neck": 0.0}, 0.5
    )

    assert plan.joints == ("head.rothead", "head.neck")
    assert plan.positions == (1.0, -0.3)
    assert math.isclose(plan.duration, 2.0)


def test_a_move_to_the_current_position_takes_no_time() -> None:
    assert plan_move({"head.rothead": 0.25}, {"head.rothead": 0.25}, 0.5).duration == 0.0


def test_planning_needs_a_positive_speed() -> None:
    with pytest.raises(ValueError, match="positive"):
        plan_move({"head.rothead": 1.0}, {"head.rothead": 0.0}, 0.0)


@pytest.mark.parametrize(
    ("requested", "expected"),
    [(None, 0.5), (0.25, 0.25), (5.0, 1.0)],
    ids=["the default", "a slower request", "capped by the joint"],
)
def test_speed_is_the_request_or_the_default_under_the_joint_cap(
    requested: float | None, expected: float
) -> None:
    assert choose_speed(requested, 0.5, {"head.rothead": 1.0, "head.neck": 2.0}) == expected


# Configuration


@pytest.mark.parametrize("name", ["rothead", "head.rot.head", "head.", "9head.rothead", "a b.c"])
def test_a_joint_name_is_assembly_dot_joint(name: str) -> None:
    with pytest.raises(ValueError, match=r"assembly\.joint"):
        JointConfig(name=name, lower=-1.0, upper=1.0)


def test_joint_limits_and_speed_must_make_sense() -> None:
    with pytest.raises(ValueError, match="lower limit"):
        JointConfig(name="head.rothead", lower=1.0, upper=-1.0)
    with pytest.raises(ValueError, match="finite"):
        JointConfig(name="head.rothead", lower=-math.inf, upper=1.0)
    with pytest.raises(ValueError, match="max_speed"):
        JointConfig(name="head.rothead", lower=-1.0, upper=1.0, max_speed=0.0)


def test_joints_group_by_assembly_in_order() -> None:
    grouped = group_by_assembly(JOINTS)

    assert list(grouped) == ["head", "leftArm"]
    assert [joint.name for joint in grouped["head"]] == ["head.rothead", "head.neck"]
    assert trajectory_action("head") == "/head_trajectory_controller/follow_joint_trajectory"


def test_a_provider_needs_distinct_joints_and_a_valid_robot() -> None:
    with pytest.raises(ValueError, match="at least one joint"):
        Ros2Provider(robot_id=ROBOT_ID, joints=())
    with pytest.raises(ValueError, match="unique"):
        Ros2Provider(robot_id=ROBOT_ID, joints=(JOINTS[0], JOINTS[0]))
    with pytest.raises(ValueError):
        Ros2Provider(robot_id="Not A Robot Id", joints=JOINTS)


def test_the_provider_describes_itself_as_a_mock_target() -> None:
    provider = Ros2Provider(robot_id=ROBOT_ID, joints=JOINTS)

    assert isinstance(provider, Provider)
    assert provider.info.id == "ros2"
    assert provider.info.target.value == "mock"
    assert provider.info.capabilities == ("joint.move",)
    assert provider.info.position_evidence is ValueKind.SIMULATED


# The mock target's configuration


def test_the_mock_description_has_one_hardware_component_per_assembly() -> None:
    robot = ElementTree.fromstring(mock_description(ROBOT_ID, JOINTS))  # noqa: S314 - our own text

    components = {
        element.attrib["name"]: [joint.attrib["name"] for joint in element.findall("joint")]
        for element in robot.findall("ros2_control")
    }
    assert components == {"head": ["head.rothead", "head.neck"], "leftArm": ["leftArm.bicep"]}
    assert all(
        element.findtext("hardware/plugin") == "mock_components/GenericSystem"
        for element in robot.findall("ros2_control")
    )
    assert [joint.attrib["name"] for joint in robot.findall("joint")] == [j.name for j in JOINTS]


def test_a_mock_joint_starts_inside_its_limits() -> None:
    joints = (JointConfig(name="arm.elbow", lower=0.5, upper=1.5),)

    robot = ElementTree.fromstring(mock_description(ROBOT_ID, joints))  # noqa: S314 - our own text

    assert robot.findtext("ros2_control/joint/state_interface/param") == "0.5"


def test_the_mock_graph_starts_with_nothing_armed() -> None:
    text = mock_controllers(JOINTS)

    assert "inactive: [head, leftArm]" in text
    assert (
        "head_trajectory_controller:\n  ros__parameters:\n    joints: [head.rothead, head.neck]"
        in text
    )
    assert "leftArm_trajectory_controller:\n  ros__parameters:\n    joints: [leftArm.bicep]" in text


# What the lifecycle states and result codes mean


@pytest.mark.parametrize(
    ("hardware", "controller", "expected"),
    [
        ("inactive", "inactive", ArmState.DISARMED),
        ("active", "active", ArmState.ARMED),
        # Half-armed states are reported armed: something there could still move.
        ("inactive", "active", ArmState.ARMED),
        ("active", "inactive", ArmState.ARMED),
        ("unconfigured", "inactive", ArmState.UNKNOWN),
        ("active", "unconfigured", ArmState.UNKNOWN),
        (None, "inactive", ArmState.UNKNOWN),
        ("inactive", None, ArmState.UNKNOWN),
    ],
)
def test_disarmed_means_neither_hardware_nor_controller_is_active(
    hardware: str | None, controller: str | None, expected: ArmState
) -> None:
    assert arm_state(hardware, controller) is expected


def test_a_tolerance_violation_is_a_stall_and_anything_else_is_internal() -> None:
    codes = FollowJointTrajectory.Result

    assert failure_code(codes.GOAL_TOLERANCE_VIOLATED) is ErrorCode.STALLED
    assert failure_code(codes.PATH_TOLERANCE_VIOLATED) is ErrorCode.STALLED
    assert failure_code(codes.INVALID_GOAL) is ErrorCode.INTERNAL
    assert failure_code(codes.INVALID_JOINTS) is ErrorCode.INTERNAL
    assert failure_code(codes.OLD_HEADER_TIMESTAMP) is ErrorCode.INTERNAL


def test_the_contract_reads_goal_status_codes_as_action_msgs_defines_them() -> None:
    assert state_from_goal_status(GoalStatus.STATUS_UNKNOWN) is OperationState.OUTCOME_UNKNOWN
    assert state_from_goal_status(GoalStatus.STATUS_ACCEPTED) is OperationState.ACCEPTED
    assert state_from_goal_status(GoalStatus.STATUS_EXECUTING) is OperationState.RUNNING
    assert state_from_goal_status(GoalStatus.STATUS_CANCELING) is OperationState.CANCELLING
    assert state_from_goal_status(GoalStatus.STATUS_SUCCEEDED) is OperationState.COMPLETED
    assert state_from_goal_status(GoalStatus.STATUS_CANCELED) is OperationState.CANCELLED
    assert state_from_goal_status(GoalStatus.STATUS_ABORTED) is OperationState.FAILED


# A provider that is not connected


def test_a_provider_that_never_started_reports_nothing_and_refuses_everything() -> None:
    async def body() -> None:
        provider = Ros2Provider(robot_id=ROBOT_ID, joints=JOINTS)
        request = move({"head.rothead": 0.5})

        status = await provider.status()
        refused = await provider.submit(request)

        assert not status.connected
        assert status.session_id is None
        assert [a.name for a in status.assemblies] == ["head", "leftArm"]
        assert all(a.arm_state is ArmState.UNKNOWN for a in status.assemblies)
        assert all(o.kind is ValueKind.UNKNOWN for o in await provider.observe())
        assert refused.state is OperationState.REJECTED
        assert refused.error is ErrorCode.PROVIDER_UNAVAILABLE
        assert await provider.history(request.operation_id) == (refused,)
        with pytest.raises(ProviderError) as arming:
            await provider.arm("head")
        assert arming.value.code is ErrorCode.PROVIDER_UNAVAILABLE
        with pytest.raises(ProviderError) as cancelling:
            await provider.cancel(uuid4())
        assert cancelling.value.code is ErrorCode.UNKNOWN_OPERATION
        await provider.stop()  # stopping what never started is not an error

    asyncio.run(body())


def test_start_gives_up_when_there_is_no_graph() -> None:
    async def body() -> None:
        provider = Ros2Provider(
            robot_id=ROBOT_ID,
            joints=JOINTS,
            domain_id=DOMAIN_ID,
            timing=Timing(connect_timeout=1.0),
        )
        began = time.monotonic()

        with pytest.raises(ProviderError) as raised:
            await provider.start()

        assert raised.value.code is ErrorCode.PROVIDER_UNAVAILABLE
        assert "controller manager services are not available" in raised.value.message
        assert time.monotonic() - began < 5.0
        assert not (await provider.status()).connected

    asyncio.run(body())
