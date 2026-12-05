"""The rclpy side of the provider. Nothing else in this package imports rclpy.

Two threads meet here, and each keeps to its own objects:

- The spin thread runs the rclpy executor. Once it has started, the node and every client
  are touched on that thread only.
- The asyncio thread runs the provider. It reaches rclpy through `_run` (call a function
  on the spin thread) and `_await` (start an rclpy future there and await it here).
- The spin thread reaches the provider through `_post`, which is
  `loop.call_soon_threadsafe`. Provider state is therefore read and written on the
  asyncio thread alone and needs no lock.

Every wait for the graph ends after `call_timeout` seconds with `GraphUnavailable`.
"""

import asyncio
import contextlib
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any
from uuid import UUID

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
from lifecycle_msgs.msg import State
from rclpy.action.client import ActionClient
from rclpy.context import Context
from rclpy.executors import SingleThreadedExecutor
from rclpy.qos import qos_profile_action_status_default, qos_profile_sensor_data
from sensor_msgs.msg import JointState
from trajectory_msgs.msg import JointTrajectoryPoint
from unique_identifier_msgs.msg import UUID as UUIDMsg

from .config import CONTROLLER_MANAGER, JOINT_STATES_TOPIC, trajectory_action


class GraphUnavailable(Exception):
    """The ROS 2 graph did not answer in time, or this connection to it was closed."""


@dataclass(frozen=True)
class JointSample:
    """One `/joint_states` message."""

    positions: dict[str, float]
    stamp: datetime  # the header stamp, from the controller manager's clock
    received: float  # `time.monotonic()` when the message arrived


@dataclass(frozen=True)
class ControllerInfo:
    state: str  # the lifecycle label: unconfigured, inactive, active, finalized
    command_interfaces: frozenset[str]


@dataclass(frozen=True)
class GoalResult:
    """How the action server says a goal ended."""

    status: int  # action_msgs/GoalStatus
    error_code: int  # control_msgs FollowJointTrajectory.Result
    error_string: str


@dataclass(frozen=True)
class GraphCallbacks:
    """What the graph tells the provider. Each is called on the asyncio thread."""

    on_joint_sample: Callable[[JointSample], None]
    on_goal_status: Callable[[str, Sequence[tuple[UUID, int]]], None]
    on_goal_result: Callable[[UUID, GoalResult], None]
    on_failure: Callable[[str], None]


def _resolve(future: asyncio.Future[Any], value: Any) -> None:
    if not future.done():
        future.set_result(value)


def _reject(future: asyncio.Future[Any], error: BaseException) -> None:
    if not future.done():
        future.set_exception(error)


def _duration(seconds: float) -> Any:
    whole = int(seconds)
    return DurationMsg(sec=whole, nanosec=round((seconds - whole) * 1e9))


def _goal_result(done: Any) -> GoalResult:
    try:
        reply = done.result()
    except Exception as error:
        return GoalResult(status=0, error_code=0, error_string=f"no result: {error}")
    return GoalResult(
        status=int(reply.status),
        error_code=int(reply.result.error_code),
        error_string=str(reply.result.error_string),
    )


class RosGraph:
    """One connection to the ROS 2 graph: a node, its clients, and the thread that spins them."""

    def __init__(
        self,
        *,
        node_name: str,
        domain_id: int | None,
        assemblies: Sequence[str],
        callbacks: GraphCallbacks,
        loop: asyncio.AbstractEventLoop,
        call_timeout: float,
    ) -> None:
        self._node_name = node_name
        self._domain_id = domain_id
        self._assemblies = tuple(assemblies)
        self._callbacks = callbacks
        self._loop = loop
        self._call_timeout = call_timeout
        self._closed = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._waiting: set[asyncio.Future[Any]] = set()
        self._context: Any = None
        self._node: Any = None
        self._executor: Any = None
        self._list_controllers: Any = None
        self._list_hardware: Any = None
        self._switch: Any = None
        self._set_hardware: Any = None
        self._actions: dict[str, Any] = {}
        self._goals: dict[UUID, Any] = {}

    # Opening and closing. Both are called on the asyncio thread.

    def open(self) -> None:
        """Create the node and start spinning it. Nothing is sent to any controller."""
        self._context = Context()
        # An empty argument list: this node must not read the host program's command line.
        rclpy.init(args=[], context=self._context, domain_id=self._domain_id)
        node = rclpy.create_node(
            self._node_name,
            context=self._context,
            use_global_arguments=False,
            start_parameter_services=False,
        )
        self._node = node
        manager = CONTROLLER_MANAGER
        self._list_controllers = node.create_client(ListControllers, f"{manager}/list_controllers")
        self._list_hardware = node.create_client(
            ListHardwareComponents, f"{manager}/list_hardware_components"
        )
        self._switch = node.create_client(SwitchController, f"{manager}/switch_controller")
        self._set_hardware = node.create_client(
            SetHardwareComponentState, f"{manager}/set_hardware_component_state"
        )
        node.create_subscription(
            JointState, JOINT_STATES_TOPIC, self._on_joint_state, qos_profile_sensor_data
        )
        for assembly in self._assemblies:
            action = trajectory_action(assembly)
            self._actions[assembly] = ActionClient(node, FollowJointTrajectory, action)
            # rclpy keeps goal status to itself, so the provider reads the status topic too.
            # It also shows goals that some other client sent to the same controller.
            node.create_subscription(
                GoalStatusArray,
                f"{action}/_action/status",
                partial(self._on_status, assembly),
                qos_profile_action_status_default,
            )
        self._executor = SingleThreadedExecutor(context=self._context)
        self._executor.add_node(node)
        self._thread = threading.Thread(target=self._spin, name=self._node_name, daemon=True)
        self._thread.start()

    def close(self) -> None:
        """Stop spinning and destroy the node. Callbacks still queued are dropped."""
        if self._closed:
            return
        self._closed = True
        self._stop.set()
        for future in self._waiting:
            _reject(future, GraphUnavailable("the connection to the ROS 2 graph was closed"))
        self._waiting.clear()
        if self._executor is not None:
            self._executor.wake()
        if self._thread is not None:
            self._thread.join(timeout=5.0)
        # The spin thread has stopped, so nothing below races with it.
        if self._executor is not None:
            self._executor.shutdown(timeout_sec=0)
        for action in self._actions.values():
            action.destroy()
        if self._node is not None:
            self._node.destroy_node()
        if self._context is not None:
            self._context.try_shutdown()

    # The spin thread

    def _spin(self) -> None:
        reason = "the rclpy context was shut down"
        try:
            while not self._stop.is_set() and self._context.ok():
                self._executor.spin_once(timeout_sec=0.1)
        except Exception as error:
            reason = f"the rclpy executor failed: {error!r}"
        if not self._stop.is_set():
            self._post(self._callbacks.on_failure, reason)

    def _post(self, callback: Callable[..., None], *args: Any) -> None:
        """Run a callback on the asyncio thread, unless this graph was closed in the meantime."""

        def deliver() -> None:
            if not self._closed:
                callback(*args)

        # A closed loop means the provider was abandoned without `stop`. Nothing to tell.
        with contextlib.suppress(RuntimeError):
            self._loop.call_soon_threadsafe(deliver)

    def _on_joint_state(self, message: Any) -> None:
        stamp = message.header.stamp
        sample = JointSample(
            positions=dict(zip(message.name, message.position, strict=False)),
            stamp=datetime.fromtimestamp(stamp.sec, UTC)
            + timedelta(microseconds=stamp.nanosec // 1000),
            received=time.monotonic(),
        )
        self._post(self._callbacks.on_joint_sample, sample)

    def _on_status(self, assembly: str, message: Any) -> None:
        statuses = tuple(
            (UUID(bytes=bytes(entry.goal_info.goal_id.uuid)), int(entry.status))
            for entry in message.status_list
        )
        self._post(self._callbacks.on_goal_status, assembly, statuses)

    # Crossing from the asyncio thread to the spin thread

    def _require_open(self) -> None:
        if self._closed:
            raise GraphUnavailable("the connection to the ROS 2 graph was closed")

    async def _wait(self, future: asyncio.Future[Any], what: str, extra: float = 0.0) -> Any:
        self._require_open()
        self._waiting.add(future)
        try:
            async with asyncio.timeout(self._call_timeout + extra):
                return await future
        except TimeoutError as error:
            raise GraphUnavailable(
                f"no answer to {what} within {self._call_timeout:g} s"
            ) from error
        finally:
            self._waiting.discard(future)

    async def _run(self, function: Callable[[], Any], what: str) -> Any:
        """Call a function on the spin thread and return what it returns."""
        self._require_open()
        result: asyncio.Future[Any] = self._loop.create_future()

        def work() -> None:
            try:
                value = function()
            except Exception as error:
                self._post(_reject, result, error)
            else:
                self._post(_resolve, result, value)

        self._executor.create_task(work)
        return await self._wait(result, what)

    async def _await(self, start: Callable[[], Any], what: str, extra: float = 0.0) -> Any:
        """Start an rclpy future on the spin thread and wait for its result here."""
        self._require_open()
        result: asyncio.Future[Any] = self._loop.create_future()

        def finished(done: Any) -> None:
            try:
                value = done.result()
            except Exception as error:
                self._post(_reject, result, error)
            else:
                self._post(_resolve, result, value)

        def begin() -> None:
            try:
                start().add_done_callback(finished)
            except Exception as error:
                self._post(_reject, result, error)

        self._executor.create_task(begin)
        return await self._wait(result, what, extra)

    # The controller manager

    async def services_ready(self) -> bool:
        clients = (self._list_controllers, self._list_hardware, self._switch, self._set_hardware)
        return bool(
            await self._run(
                lambda: all(client.service_is_ready() for client in clients),
                "a readiness check",
            )
        )

    async def hardware_states(self) -> dict[str, str]:
        """The lifecycle label of each hardware component, by name."""
        reply = await self._await(
            lambda: self._list_hardware.call_async(ListHardwareComponents.Request()),
            "list_hardware_components",
        )
        return {str(component.name): str(component.state.label) for component in reply.component}

    async def controllers(self) -> dict[str, ControllerInfo]:
        reply = await self._await(
            lambda: self._list_controllers.call_async(ListControllers.Request()),
            "list_controllers",
        )
        return {
            str(controller.name): ControllerInfo(
                state=str(controller.state),
                command_interfaces=frozenset(
                    str(name) for name in controller.required_command_interfaces
                ),
            )
            for controller in reply.controller
        }

    async def set_hardware_active(self, component: str, active: bool) -> tuple[bool, str]:
        """Move a hardware component to `active` or `inactive`. Return success and its state."""
        request = SetHardwareComponentState.Request()
        request.name = component
        request.target_state.id = (
            State.PRIMARY_STATE_ACTIVE if active else State.PRIMARY_STATE_INACTIVE
        )
        request.target_state.label = "active" if active else "inactive"
        reply = await self._await(
            lambda: self._set_hardware.call_async(request), "set_hardware_component_state"
        )
        return bool(reply.ok), str(reply.state.label)

    async def switch_controllers(
        self, *, activate: Sequence[str], deactivate: Sequence[str]
    ) -> tuple[bool, str]:
        """Activate and deactivate controllers, all or nothing. Return success and the reason."""
        request = SwitchController.Request()
        request.activate_controllers = list(activate)
        request.deactivate_controllers = list(deactivate)
        request.strictness = SwitchController.Request.STRICT
        # The controller manager gives up on the switch after this long and says so. The
        # extra second lets that answer arrive before this side gives up on the call.
        request.timeout = _duration(self._call_timeout)
        reply = await self._await(
            lambda: self._switch.call_async(request), "switch_controller", extra=1.0
        )
        return bool(reply.ok), str(reply.message)

    # The trajectory action

    async def action_ready(self, assembly: str) -> bool:
        return bool(await self._run(self._actions[assembly].server_is_ready, "a readiness check"))

    async def send_goal(
        self,
        assembly: str,
        goal_id: UUID,
        joints: Sequence[str],
        positions: Sequence[float],
        duration: float,
    ) -> bool:
        """Send one trajectory point as a goal with the given ID. Return whether it was accepted.

        `duration` is the time from the start of the move to the point, in seconds. The
        result of an accepted goal arrives later through `on_goal_result`.
        """
        point = JointTrajectoryPoint()
        point.positions = [float(position) for position in positions]
        point.time_from_start = _duration(duration)
        goal = FollowJointTrajectory.Goal()
        goal.trajectory.joint_names = list(joints)
        goal.trajectory.points = [point]
        client = self._actions[assembly]

        def send() -> Any:
            return client.send_goal_async(goal, goal_uuid=UUIDMsg(uuid=list(goal_id.bytes)))

        handle = await self._await(send, "a goal request")
        if not handle.accepted:
            return False

        def follow() -> None:
            self._goals[goal_id] = handle
            handle.get_result_async().add_done_callback(partial(self._on_result, goal_id))

        await self._run(follow, "a result request")
        return True

    def _on_result(self, goal_id: UUID, done: Any) -> None:
        self._goals.pop(goal_id, None)
        self._post(self._callbacks.on_goal_result, goal_id, _goal_result(done))

    async def cancel_goal(self, goal_id: UUID) -> bool:
        """Ask the controller to cancel a goal. Return whether it says the goal is cancelling."""

        def cancel() -> Any:
            handle = self._goals.get(goal_id)
            if handle is None:
                raise LookupError("the goal has already ended")
            return handle.cancel_goal_async()

        try:
            reply = await self._await(cancel, "a cancel request")
        except LookupError:
            return False
        return any(bytes(info.goal_id.uuid) == goal_id.bytes for info in reply.goals_canceling)
