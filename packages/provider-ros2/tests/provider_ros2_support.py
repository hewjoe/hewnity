"""Shared test support: the mock graph process, the conformance harness, and a raw client.

`conftest.py` puts this directory on `sys.path`, because the repository runs pytest in
importlib mode, where test modules cannot otherwise import a helper beside them.
"""

import asyncio
import contextlib
import os
import shutil
import signal
import subprocess
import time
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import rclpy
from action_msgs.msg import GoalStatusArray
from builtin_interfaces.msg import Duration as DurationMsg
from control_msgs.action import FollowJointTrajectory
from controller_manager_msgs.srv import (
    ListControllers,
    ListHardwareComponents,
    SetHardwareComponentState,
    SwitchController,
)
from hewnity_contracts import (
    JointMoveArgs,
    JointMoveRequest,
    OperationEvent,
    Provider,
)
from hewnity_provider_ros2 import JointConfig, Ros2Provider, Timing
from hewnity_provider_ros2.config import (
    CONTROLLER_MANAGER,
    JOINT_STATES_TOPIC,
    trajectory_action,
)
from hewnity_provider_ros2.mock import MOCK_LAUNCH_FILE, write_mock_config
from hewnity_testkit import DEFAULT_JOINTS, HarnessJoint, ProviderHarness
from lifecycle_msgs.msg import State
from rclpy.action.client import ActionClient
from rclpy.context import Context
from rclpy.executors import SingleThreadedExecutor
from rclpy.qos import qos_profile_action_status_default, qos_profile_sensor_data
from sensor_msgs.msg import JointState
from trajectory_msgs.msg import JointTrajectoryPoint
from unique_identifier_msgs.msg import UUID as UUIDMsg

ROBOT_ID = "test-robot"
JOINTS: tuple[JointConfig, ...] = tuple(
    JointConfig(name=joint.name, lower=joint.lower, upper=joint.upper, max_speed=joint.max_speed)
    for joint in DEFAULT_JOINTS
)

# The first launch after an install is slow on macOS (about 20 s); later ones take about 3 s.
TIMING = Timing(connect_timeout=45.0)


def _choose_domain_id() -> int:
    """One domain per test run: 1 to 100, which every platform's port range allows."""
    chosen = os.environ.get("HEWNITY_TEST_ROS_DOMAIN_ID")
    return int(chosen) if chosen else 1 + os.getpid() % 100


DOMAIN_ID = _choose_domain_id()


def ros2_command() -> str:
    ros2 = shutil.which("ros2")
    assert ros2, "the ros2 command is not on PATH; run the tests with `just ros-test`"
    return ros2


class MockGraph:
    """One `ros2 launch` of the mock target, in its own process group."""

    def __init__(self, directory: Path, joints: Sequence[JointConfig] = JOINTS) -> None:
        self._config = write_mock_config(directory, ROBOT_ID, joints)
        self.log = directory / "launch.log"
        self._process: subprocess.Popen[bytes] | None = None

    def start(self) -> None:
        with self.log.open("ab") as log:
            self._process = subprocess.Popen(  # noqa: S603 - a fixed command, no shell
                [
                    ros2_command(),
                    "launch",
                    str(MOCK_LAUNCH_FILE),
                    *self._config.launch_arguments(),
                ],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,  # its own process group, so all of it can be stopped
            )

    def stop(self) -> None:
        """Interrupt the launch as Ctrl-C would, then make sure the whole group is gone."""
        process = self._process
        if process is None:
            return
        self._process = None
        if process.poll() is None:
            process.send_signal(signal.SIGINT)
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.wait(timeout=10)
        self._kill_group(process)

    def kill(self) -> None:
        """Kill every process of the graph at once, as a crash or a power loss would."""
        process = self._process
        if process is not None:
            self._process = None
            self._kill_group(process)

    def _kill_group(self, process: subprocess.Popen[bytes]) -> None:
        group = process.pid  # the launch process leads the group it was started in
        with contextlib.suppress(ProcessLookupError):
            os.killpg(group, signal.SIGKILL)
        process.wait(timeout=10)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                os.killpg(group, 0)
            except ProcessLookupError:
                return
            except PermissionError:
                pass  # macOS answers this while the group holds only processes being reaped
            time.sleep(0.02)
        raise AssertionError(f"processes of the mock graph are still running; see {self.log}")


class Ros2MockHarness(ProviderHarness):
    """Drives the ROS 2 provider against a mock graph it starts on first use.

    Time is real: `advance` waits. `disconnect` kills the graph and waits for the provider
    to notice. `stall` is not possible, because mock hardware cannot hold one joint still.
    """

    supports_faults = True

    def __init__(self, directory: Path) -> None:
        self._directory = directory
        self._graphs: list[MockGraph] = []
        self._provider: Ros2Provider | None = None

    @property
    def provider(self) -> Provider:
        return self.ros2_provider

    @property
    def ros2_provider(self) -> Ros2Provider:
        if self._provider is None:
            self.launch()
            self._provider = self.new_provider()
        return self._provider

    def new_provider(self, joints: Sequence[JointConfig] = JOINTS) -> Ros2Provider:
        """Another provider for the same robot and graph, as after a restart."""
        return Ros2Provider(robot_id=ROBOT_ID, joints=joints, domain_id=DOMAIN_ID, timing=TIMING)

    def launch(self) -> MockGraph:
        graph = MockGraph(self._directory / f"graph-{len(self._graphs)}")
        self._graphs.append(graph)
        graph.start()
        return graph

    @property
    def joints(self) -> Sequence[HarnessJoint]:
        return tuple(HarnessJoint(joint.name, joint.lower, joint.upper) for joint in JOINTS)

    def now(self) -> datetime:
        return datetime.now(UTC)

    async def advance(self, seconds: float) -> None:
        await asyncio.sleep(seconds)

    async def disconnect(self) -> None:
        self._graphs[-1].kill()
        deadline = time.monotonic() + 10
        while (await self.ros2_provider.status()).connected:
            assert time.monotonic() < deadline, "the provider did not notice the lost graph"
            await asyncio.sleep(0.05)

    async def reconnect(self) -> None:
        self.launch()
        await self.ros2_provider.start()

    async def stall(self, joint: str) -> None:
        raise NotImplementedError("mock hardware cannot stall a single joint at run time")

    def close(self) -> None:
        for graph in self._graphs:
            graph.stop()


def run(harness: Ros2MockHarness, body: Callable[[Ros2Provider], Awaitable[None]]) -> None:
    """Start the harness's provider, run a test body, and stop the provider."""

    async def main() -> None:
        provider = harness.ros2_provider
        await provider.start()
        try:
            await body(provider)
        finally:
            await provider.stop()

    asyncio.run(main())


def move(targets: dict[str, float], *, max_speed: float | None = None) -> JointMoveRequest:
    return JointMoveRequest(
        robot_id=ROBOT_ID,
        principal="operator:test",
        issued_at=datetime.now(UTC),
        args=JointMoveArgs(targets=targets, max_speed=max_speed),
    )


async def until_terminal(
    provider: Provider, operation_id: UUID, limit: float = 30.0
) -> OperationEvent:
    deadline = time.monotonic() + limit
    while True:
        event = (await provider.history(operation_id))[-1]
        if event.terminal:
            return event
        assert time.monotonic() < deadline, f"still '{event.state.value}' after {limit} s"
        await asyncio.sleep(0.02)


async def position(provider: Provider, joint: str) -> float:
    for observation in await provider.observe():
        if observation.name == f"{joint}.position":
            assert observation.value is not None, f"{joint} has no known position"
            return observation.value
    raise AssertionError(f"no position reported for {joint}")


def _duration(seconds: float) -> Any:
    whole = int(seconds)
    return DurationMsg(sec=whole, nanosec=round((seconds - whole) * 1e9))


class RawGraph:
    """A plain ROS 2 client beside the provider: what a ROS tool outside Hewnity would be.

    Every method blocks while it spins its own node. From an async test, call it through
    `asyncio.to_thread` so the provider's loop keeps running.
    """

    def __init__(self) -> None:
        self._context = Context()
        rclpy.init(args=[], context=self._context, domain_id=DOMAIN_ID)
        self._node = rclpy.create_node(
            f"raw_client_{uuid4().hex[:8]}",
            context=self._context,
            use_global_arguments=False,
            start_parameter_services=False,
        )
        self._executor = SingleThreadedExecutor(context=self._context)
        self._executor.add_node(self._node)
        self._services: dict[str, Any] = {}
        self._actions: dict[str, Any] = {}
        self.statuses: dict[str, list[tuple[UUID, int]]] = {}
        self.samples: list[tuple[float, dict[str, float]]] = []
        self._node.create_subscription(
            JointState, JOINT_STATES_TOPIC, self._on_joint_state, qos_profile_sensor_data
        )

    def close(self) -> None:
        self._executor.shutdown(timeout_sec=0)
        self._node.destroy_node()
        self._context.try_shutdown()

    def _on_joint_state(self, message: Any) -> None:
        self.samples.append(
            (time.monotonic(), dict(zip(message.name, message.position, strict=False)))
        )

    def spin(self, seconds: float) -> None:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self._executor.spin_once(timeout_sec=0.01)

    def _wait(self, future: Any, limit: float = 10.0) -> Any:
        self._executor.spin_until_future_complete(future, timeout_sec=limit)
        assert future.done(), "the ROS 2 graph did not answer"
        return future.result()

    def _call(self, service_type: Any, name: str, request: Any) -> Any:
        client = self._services.get(name)
        if client is None:
            client = self._node.create_client(service_type, f"{CONTROLLER_MANAGER}/{name}")
            self._services[name] = client
        deadline = time.monotonic() + 30
        while not client.service_is_ready():
            assert time.monotonic() < deadline, f"no service {name}"
            self.spin(0.05)
        return self._wait(client.call_async(request))

    def position(self, joint: str) -> float:
        self.spin(0.05)
        assert self.samples, "no joint state heard"
        return self.samples[-1][1][joint]

    def hardware(self) -> dict[str, str]:
        """The lifecycle label of every hardware component."""
        reply = self._call(
            ListHardwareComponents, "list_hardware_components", ListHardwareComponents.Request()
        )
        return {component.name: component.state.label for component in reply.component}

    def controllers(self) -> dict[str, tuple[str, list[str]]]:
        """The state and the claimed interfaces of every controller."""
        reply = self._call(ListControllers, "list_controllers", ListControllers.Request())
        return {c.name: (c.state, list(c.claimed_interfaces)) for c in reply.controller}

    def set_hardware(self, component: str, *, active: bool) -> tuple[bool, str]:
        request = SetHardwareComponentState.Request()
        request.name = component
        request.target_state.id = (
            State.PRIMARY_STATE_ACTIVE if active else State.PRIMARY_STATE_INACTIVE
        )
        request.target_state.label = "active" if active else "inactive"
        reply = self._call(SetHardwareComponentState, "set_hardware_component_state", request)
        return reply.ok, reply.state.label

    def switch(
        self,
        *,
        activate: Sequence[str] = (),
        deactivate: Sequence[str] = (),
        strict: bool = True,
    ) -> tuple[bool, str]:
        request = SwitchController.Request()
        request.activate_controllers = list(activate)
        request.deactivate_controllers = list(deactivate)
        request.strictness = (
            SwitchController.Request.STRICT if strict else SwitchController.Request.BEST_EFFORT
        )
        request.timeout = _duration(5.0)
        reply = self._call(SwitchController, "switch_controller", request)
        return reply.ok, reply.message

    def _action(self, assembly: str) -> Any:
        client = self._actions.get(assembly)
        if client is None:
            name = trajectory_action(assembly)
            client = ActionClient(self._node, FollowJointTrajectory, name)
            self._actions[assembly] = client
            log = self.statuses.setdefault(assembly, [])

            def on_status(message: Any) -> None:
                log.extend(
                    (UUID(bytes=bytes(entry.goal_info.goal_id.uuid)), int(entry.status))
                    for entry in message.status_list
                )

            self._node.create_subscription(
                GoalStatusArray,
                f"{name}/_action/status",
                on_status,
                qos_profile_action_status_default,
            )
        return client

    def watch_status(self, assembly: str) -> None:
        """Start recording the action status topic of an assembly's controller."""
        self._action(assembly)
        self.spin(0.3)

    def status_codes(self, assembly: str, goal_id: UUID) -> list[int]:
        """The distinct status codes seen for one goal, in order."""
        codes: list[int] = []
        for seen, code in self.statuses.get(assembly, []):
            if seen == goal_id and (not codes or codes[-1] != code):
                codes.append(code)
        return codes

    def send_goal(
        self, assembly: str, targets: dict[str, float], seconds: float, goal_id: UUID | None = None
    ) -> Any:
        """Send a trajectory goal straight to the controller. Return the goal handle."""
        client = self._action(assembly)
        deadline = time.monotonic() + 30
        while not client.server_is_ready():
            assert time.monotonic() < deadline, f"no action server for {assembly}"
            self.spin(0.05)
        point = JointTrajectoryPoint()
        point.positions = [float(value) for value in targets.values()]
        point.time_from_start = _duration(seconds)
        goal = FollowJointTrajectory.Goal()
        goal.trajectory.joint_names = list(targets)
        goal.trajectory.points = [point]
        goal_uuid = None if goal_id is None else UUIDMsg(uuid=list(goal_id.bytes))
        return self._wait(client.send_goal_async(goal, goal_uuid=goal_uuid))

    def result(self, handle: Any, limit: float = 30.0) -> tuple[int, int, str]:
        """Wait for a goal to end. Return its status, error code, and error string."""
        reply = self._wait(handle.get_result_async(), limit)
        return reply.status, reply.result.error_code, reply.result.error_string

    def cancel(self, handle: Any) -> int:
        return self._wait(handle.cancel_goal_async()).return_code
