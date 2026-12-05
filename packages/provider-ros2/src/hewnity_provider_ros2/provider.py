"""The ROS 2 provider: `joint.move` as a FollowJointTrajectory goal (HEW-ADR-0003).

What maps to what:

- An operation is one action goal. The operation ID is the goal UUID.
- Armed means the assembly's hardware component and its trajectory controller are both
  `active`. Disarming deactivates the controller first and then the hardware, because on
  ros2_control 4.49 a controller keeps moving a joint whose hardware was set `inactive`.
- Operation states come from the goal status. The provider adds what the action protocol
  does not carry: why a goal was refused, and why it ended when the provider ended it.
- Positions come from `/joint_states`.

One assembly runs one operation at a time. The joint trajectory controller replaces its
active goal when it accepts a new one, so a second operation on a busy assembly is refused
here, even when it names a different joint.
"""

import asyncio
import logging
import math
import time
from collections.abc import AsyncIterator, Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID, uuid4

from hewnity_contracts import (
    TERMINAL_STATES,
    ArmState,
    AssemblyStatus,
    ErrorCode,
    JointMoveRequest,
    Observation,
    OperationEvent,
    OperationRequest,
    OperationState,
    ProviderError,
    ProviderInfo,
    ProviderStatus,
    Target,
    Unit,
    ValueKind,
    assembly_of,
    can_transition,
    state_from_goal_status,
)

from ._ros import (
    ControllerInfo,
    GoalResult,
    GraphCallbacks,
    GraphUnavailable,
    JointSample,
    RosGraph,
)
from .config import (
    JointConfig,
    Timing,
    group_by_assembly,
    hardware_component,
    position_interface,
    trajectory_controller,
)
from .trajectory import choose_speed, plan_move

_ID = "ros2"
_VERSION = "0.1.0"
_ACTIVE = "active"
_INACTIVE = "inactive"
_CONFIGURED = frozenset({_INACTIVE, _ACTIVE})

# control_msgs/action/FollowJointTrajectory result codes that mean a joint fell short.
_PATH_TOLERANCE_VIOLATED = -4
_GOAL_TOLERANCE_VIOLATED = -5

# action_msgs/GoalStatus codes of a goal that has not ended.
_UNFINISHED_GOAL = frozenset({1, 2, 3})

_log = logging.getLogger("hewnity.provider.ros2")


def _wall_clock() -> datetime:
    return datetime.now(UTC)


def arm_state(hardware: str | None, controller: str | None) -> ArmState:
    """Say what the two lifecycle states of an assembly amount to.

    Disarmed only when neither can move a joint. If either one is active the assembly is
    reported armed, because that is the state in which something could move.
    """
    if hardware not in _CONFIGURED or controller not in _CONFIGURED:
        return ArmState.UNKNOWN
    if hardware == _INACTIVE and controller == _INACTIVE:
        return ArmState.DISARMED
    return ArmState.ARMED


def failure_code(error_code: int) -> ErrorCode:
    """Map the error code of an aborted FollowJointTrajectory goal."""
    if error_code in (_PATH_TOLERANCE_VIOLATED, _GOAL_TOLERANCE_VIOLATED):
        return ErrorCode.STALLED
    return ErrorCode.INTERNAL


@dataclass
class _Operation:
    request: OperationRequest
    events: list[OperationEvent] = field(default_factory=list[OperationEvent])
    assembly: str = ""
    targets: dict[str, float] = field(default_factory=dict[str, float])
    cancel_requested: bool = False
    goal_status: int | None = None  # the latest code seen on the action status topic
    result: GoalResult | None = None  # how the action server says the goal ended
    disarmed: str = ""  # why, when a disarm ended this operation
    preempted_by: UUID | None = None  # a goal on the same controller that was not ours
    closing: asyncio.Task[None] | None = None
    last_event: float = 0.0  # `time.monotonic()` of the latest event, to pace progress

    @property
    def state(self) -> OperationState | None:
        return self.events[-1].state if self.events else None

    @property
    def active(self) -> bool:
        """Dispatched and not yet finished."""
        return bool(self.events) and self.events[-1].state not in TERMINAL_STATES


class Ros2Provider:
    """Executes `joint.move` on a ROS 2 graph with ros2_control. Mock target only, for now.

    The provider belongs to the asyncio loop that calls `start`. Each session opens its own
    rclpy context and node, so it does not disturb a host program that also uses rclpy.
    """

    def __init__(
        self,
        *,
        robot_id: str,
        joints: Sequence[JointConfig],
        domain_id: int | None = None,
        default_speed: float = 0.5,
        timing: Timing | None = None,
        clock: Callable[[], datetime] = _wall_clock,
    ) -> None:
        """Describe the robot. Nothing connects until `start`.

        `domain_id` is the ROS domain to join; `None` leaves it to `ROS_DOMAIN_ID`.
        `clock` is what validity windows and event times are compared against.
        """
        if not joints:
            raise ValueError("a provider needs at least one joint")
        if len({joint.name for joint in joints}) != len(joints):
            raise ValueError("joint names must be unique")
        if not (math.isfinite(default_speed) and default_speed > 0):
            raise ValueError("default_speed must be positive")
        self._info = ProviderInfo(
            id=_ID,
            version=_VERSION,
            target=Target.MOCK,
            robot_id=robot_id,
            capabilities=("joint.move",),
            position_evidence=ValueKind.SIMULATED,
        )
        self._joints = {joint.name: joint for joint in joints}
        self._assemblies = group_by_assembly(joints)
        self._domain_id = domain_id
        self._default_speed = default_speed
        self._timing = timing if timing is not None else Timing()
        self._clock = clock
        self._operations: dict[UUID, _Operation] = {}
        self._graph: RosGraph | None = None
        self._session_id: str | None = None
        self._sample: JointSample | None = None
        self._sample_waiters: list[asyncio.Future[JointSample | None]] = []
        self._foreign_goals: dict[str, set[UUID]] = {}
        self._tasks: set[asyncio.Task[None]] = set()
        self._monitor: asyncio.Task[None] | None = None
        self._changed = asyncio.Event()
        self._lock = asyncio.Lock()

    # The provider contract

    @property
    def info(self) -> ProviderInfo:
        return self._info

    async def start(self) -> None:
        """Connect, wait for the graph to be complete, and leave every assembly disarmed."""
        async with self._lock:
            if self._graph is not None:
                return
            session_id = f"{_ID}-{uuid4().hex[:12]}"
            graph = RosGraph(
                node_name=f"hewnity_provider_{session_id[-12:]}",
                domain_id=self._domain_id,
                assemblies=tuple(self._assemblies),
                callbacks=GraphCallbacks(
                    on_joint_sample=self._on_joint_sample,
                    on_goal_status=self._on_goal_status,
                    on_goal_result=self._on_goal_result,
                    on_failure=self._close_session,
                ),
                loop=asyncio.get_running_loop(),
                call_timeout=self._timing.call_timeout,
            )
            self._sample = None
            self._foreign_goals.clear()
            graph.open()
            try:
                await self._wait_until_ready(graph)
                for assembly in self._assemblies:
                    await self._make_disarmed(
                        graph, assembly, f"{assembly} was disarmed at startup"
                    )
            except GraphUnavailable as error:
                graph.close()
                raise ProviderError(ErrorCode.PROVIDER_UNAVAILABLE, str(error)) from error
            except BaseException:
                graph.close()
                raise
            self._graph = graph
            self._session_id = session_id
            self._monitor = asyncio.create_task(self._watch_session(graph))
            _log.info("session %s opened", session_id, extra={"session_id": session_id})

    async def stop(self) -> None:
        """Disarm every assembly and disconnect. A move in flight stops where it is."""
        async with self._lock:
            graph = self._graph
            if graph is None:
                return
            for assembly in self._assemblies:
                reason = f"the provider was stopped and {assembly} was disarmed"
                try:
                    await self._make_disarmed(graph, assembly, reason)
                except ProviderError as error:
                    _log.warning("could not disarm %s while stopping: %s", assembly, error)
                except GraphUnavailable as error:
                    _log.warning("could not disarm while stopping: %s", error)
                    break
            self._close_session("the provider was stopped")

    async def status(self) -> ProviderStatus:
        graph = self._graph
        if graph is not None:
            try:
                lifecycle = await self._lifecycle(graph)
            except GraphUnavailable as error:
                self._close_session(str(error))
            else:
                if self._graph is graph:
                    return self._status(
                        True, {name: arm_state(*states) for name, states in lifecycle.items()}
                    )
        return self._status(False, {})

    async def arm(self, assembly: str) -> None:
        """Activate the assembly's hardware component, then its trajectory controller."""
        async with self._lock:
            graph = self._require_assembly(assembly)
            component = hardware_component(assembly)
            controller = trajectory_controller(assembly)
            try:
                hardware, controllers = await self._lifecycle_of(graph)
                if hardware.get(component) != _ACTIVE:
                    ok, now = await graph.set_hardware_active(component, True)
                    if not ok:
                        raise ProviderError(
                            ErrorCode.INTERNAL,
                            f"hardware component '{component}' did not activate; it is {now}",
                        )
                info = controllers.get(controller)
                if info is None or info.state != _ACTIVE:
                    ok, detail = await graph.switch_controllers(
                        activate=[controller], deactivate=[]
                    )
                    if not ok:
                        # Do not leave the hardware live with no controller holding it.
                        await self._make_disarmed(graph, assembly, f"{assembly} failed to arm")
                        raise ProviderError(
                            ErrorCode.INTERNAL, f"'{controller}' did not activate: {detail}"
                        )
            except GraphUnavailable as error:
                raise self._lost(error) from error

    async def disarm(self, assembly: str) -> None:
        """Deactivate the assembly's controller, then its hardware. A move in flight fails."""
        async with self._lock:
            graph = self._require_assembly(assembly)
            try:
                await self._make_disarmed(
                    graph, assembly, f"{assembly} was disarmed during execution"
                )
            except GraphUnavailable as error:
                raise self._lost(error) from error

    async def submit(self, request: OperationRequest) -> OperationEvent:
        async with self._lock:
            existing = self._operations.get(request.operation_id)
            if existing is not None:
                return existing.events[-1]
            operation = _Operation(request=request)
            self._operations[request.operation_id] = operation
            try:
                await self._dispatch(operation)
            except Exception as error:
                _log.exception("dispatch failed")
                if not operation.events:
                    self._refuse(operation, ErrorCode.INTERNAL, f"dispatch failed: {error!r}")
            return operation.events[0]

    async def cancel(self, operation_id: UUID) -> None:
        operation = self._require_operation(operation_id)
        graph = self._graph
        if not operation.active or operation.cancel_requested or graph is None:
            return
        operation.cancel_requested = True
        try:
            cancelling = await graph.cancel_goal(operation_id)
        except GraphUnavailable as error:
            raise self._lost(error) from error
        if cancelling and operation.state in (OperationState.ACCEPTED, OperationState.RUNNING):
            self._emit(operation, OperationState.CANCELLING, joints=operation.targets)

    async def history(self, operation_id: UUID) -> Sequence[OperationEvent]:
        return tuple(self._require_operation(operation_id).events)

    async def watch(self, operation_id: UUID) -> AsyncIterator[OperationEvent]:
        operation = self._require_operation(operation_id)
        seen = 0
        while True:
            changed = self._changed
            while seen < len(operation.events):
                event = operation.events[seen]
                seen += 1
                yield event
                if event.terminal:
                    return
            await changed.wait()

    async def observe(self) -> Sequence[Observation]:
        return tuple(self._observation(name) for name in self._joints)

    # Connecting

    async def _wait_until_ready(self, graph: RosGraph) -> None:
        limit = self._timing.connect_timeout
        deadline = time.monotonic() + limit
        while True:
            shortfall = await self._shortfall(graph)
            if shortfall is None:
                return
            if time.monotonic() >= deadline:
                raise ProviderError(
                    ErrorCode.PROVIDER_UNAVAILABLE,
                    f"the ROS 2 graph is not ready after {limit:g} s: {shortfall}",
                )
            await asyncio.sleep(0.1)

    async def _shortfall(self, graph: RosGraph) -> str | None:
        """Say what the graph still lacks, or `None` when the provider can use it."""
        try:
            if not await graph.services_ready():
                return "the controller manager services are not available"
            hardware, controllers = await self._lifecycle_of(graph)
            for assembly, joints in self._assemblies.items():
                component = hardware_component(assembly)
                state = hardware.get(component)
                if state not in _CONFIGURED:
                    return f"hardware component '{component}' is {state or 'missing'}"
                name = trajectory_controller(assembly)
                info = controllers.get(name)
                if info is None or info.state not in _CONFIGURED:
                    return f"controller '{name}' is {info.state if info else 'not loaded'}"
                expected = frozenset(position_interface(joint.name) for joint in joints)
                if info.command_interfaces != expected:
                    raise ProviderError(
                        ErrorCode.PROVIDER_UNAVAILABLE,
                        f"controller '{name}' commands {sorted(info.command_interfaces)}, "
                        f"but this provider was configured with {sorted(expected)}",
                    )
                if not await graph.action_ready(assembly):
                    return f"the action server of '{name}' is not available"
        except GraphUnavailable as error:
            return str(error)
        sample = self._sample
        silent = [name for name in self._joints if sample is None or name not in sample.positions]
        if silent:
            return f"no joint state yet for {', '.join(silent)}"
        return None

    async def _lifecycle_of(
        self, graph: RosGraph
    ) -> tuple[dict[str, str], dict[str, ControllerInfo]]:
        return await asyncio.gather(graph.hardware_states(), graph.controllers())

    async def _lifecycle(self, graph: RosGraph) -> dict[str, tuple[str | None, str | None]]:
        """The hardware and controller lifecycle labels of each assembly."""
        hardware, controllers = await self._lifecycle_of(graph)
        lifecycle: dict[str, tuple[str | None, str | None]] = {}
        for assembly in self._assemblies:
            info = controllers.get(trajectory_controller(assembly))
            lifecycle[assembly] = (
                hardware.get(hardware_component(assembly)),
                info.state if info else None,
            )
        return lifecycle

    async def _make_disarmed(self, graph: RosGraph, assembly: str, reason: str) -> None:
        """Deactivate the controller, then the hardware, and fail what was running there."""
        affected = [op for op in self._active() if op.assembly == assembly]
        for operation in affected:
            operation.disarmed = reason
        controller = trajectory_controller(assembly)
        component = hardware_component(assembly)
        try:
            info = (await graph.controllers()).get(controller)
            if info is not None and info.state == _ACTIVE:
                ok, detail = await graph.switch_controllers(activate=[], deactivate=[controller])
                if not ok:
                    raise ProviderError(
                        ErrorCode.INTERNAL, f"'{controller}' did not deactivate: {detail}"
                    )
            if (await graph.hardware_states()).get(component) == _ACTIVE:
                ok, now = await graph.set_hardware_active(component, False)
                if not ok:
                    raise ProviderError(
                        ErrorCode.INTERNAL,
                        f"hardware component '{component}' did not deactivate; it is {now}",
                    )
        except BaseException:
            for operation in affected:
                operation.disarmed = ""
            raise
        for operation in affected:
            await self._begin_close(operation)

    async def _watch_session(self, graph: RosGraph) -> None:
        """Notice a silent graph, and report progress on running operations."""
        timing = self._timing
        while self._graph is graph:
            await asyncio.sleep(min(0.1, timing.liveness_timeout / 4))
            if self._graph is not graph:
                return
            now = time.monotonic()
            sample = self._sample
            silence = now - sample.received if sample else math.inf
            if silence > timing.liveness_timeout:
                self._close_session(f"no joint state for {silence:.1f} s; the connection was lost")
                return
            for operation in self._active():
                due = now - operation.last_event >= timing.progress_period
                if due and operation.state is OperationState.RUNNING and operation.closing is None:
                    self._emit(operation, OperationState.RUNNING, joints=operation.targets)

    def _close_session(self, reason: str) -> None:
        """End the session. What was unfinished has an outcome nobody can establish."""
        graph = self._graph
        if graph is None:
            return
        for operation in self._active():
            self._emit(
                operation,
                OperationState.OUTCOME_UNKNOWN,
                error=ErrorCode.PROVIDER_UNAVAILABLE,
                message=reason,
            )
        _log.info("session %s closed: %s", self._session_id, reason)
        self._graph = None
        self._session_id = None
        self._sample = None
        self._foreign_goals.clear()
        waiters, self._sample_waiters = self._sample_waiters, []
        for waiter in waiters:
            if not waiter.done():
                waiter.set_result(None)  # no more joint states will come
        if self._monitor is not None and self._monitor is not asyncio.current_task():
            self._monitor.cancel()
        self._monitor = None
        graph.close()
        self._wake()

    def _lost(self, error: GraphUnavailable) -> ProviderError:
        self._close_session(str(error))
        return ProviderError(ErrorCode.PROVIDER_UNAVAILABLE, str(error))

    # Submitting

    async def _dispatch(self, operation: _Operation) -> None:
        """Refuse the request or send it as a goal. Either way the operation gets an event."""
        request = operation.request
        graph = self._graph
        if graph is None:
            return self._refuse(
                operation, ErrorCode.PROVIDER_UNAVAILABLE, "the provider is not connected"
            )
        if request.robot_id != self._info.robot_id:
            return self._refuse(
                operation,
                ErrorCode.WRONG_ROBOT,
                f"this provider serves {self._info.robot_id}, not {request.robot_id}",
            )
        if not isinstance(request, JointMoveRequest):
            return self._refuse(
                operation,
                ErrorCode.UNSUPPORTED,
                f"the ROS 2 provider does not support {request.capability}",
            )
        if self._expired(request):
            return self._expire(operation)

        targets = dict(request.args.targets)
        unknown = sorted(set(targets) - set(self._joints))
        if unknown:
            return self._refuse(
                operation, ErrorCode.UNKNOWN_TARGET, f"no joint named {', '.join(unknown)}"
            )
        for name, target in targets.items():
            joint = self._joints[name]
            if not joint.lower <= target <= joint.upper:
                return self._refuse(
                    operation,
                    ErrorCode.OUT_OF_RANGE,
                    f"{name} allows {joint.lower} to {joint.upper} rad; asked for {target}",
                )
        assemblies = sorted({assembly_of(name) for name in targets})
        if len(assemblies) > 1:
            return self._refuse(
                operation,
                ErrorCode.UNSUPPORTED,
                f"one move cannot span assemblies ({', '.join(assemblies)}): each assembly has "
                "its own trajectory controller, and one goal goes to one controller",
            )
        assembly = assemblies[0]

        try:
            hardware, controller = (await self._lifecycle(graph))[assembly]
        except GraphUnavailable as error:
            self._close_session(str(error))
            return self._refuse(operation, ErrorCode.PROVIDER_UNAVAILABLE, str(error))
        if hardware != _ACTIVE or controller != _ACTIVE:
            detail = (
                f"{assembly} is disarmed"
                if arm_state(hardware, controller) is ArmState.DISARMED
                else f"{assembly} is not fully armed: its hardware component is {hardware} and "
                f"its controller is {controller}"
            )
            return self._refuse(operation, ErrorCode.NOT_ARMED, detail)
        busy = [op for op in self._active() if op.assembly == assembly]
        if busy:
            return self._refuse(
                operation,
                ErrorCode.RESOURCE_BUSY,
                f"{assembly} is in use by operation {busy[0].request.operation_id}; "
                "its trajectory controller runs one goal at a time",
            )
        foreign = self._foreign_goals.get(assembly)
        if foreign:
            return self._refuse(
                operation,
                ErrorCode.RESOURCE_BUSY,
                f"'{trajectory_controller(assembly)}' is running goal {sorted(foreign)[0]}, "
                "which this provider did not issue",
            )
        sample = self._sample
        if sample is None or any(name not in sample.positions for name in targets):
            return self._refuse(
                operation, ErrorCode.PROVIDER_UNAVAILABLE, "no joint state to plan the move from"
            )
        if self._expired(request):
            return self._expire(operation)

        speed = choose_speed(
            request.args.max_speed,
            self._default_speed,
            {name: self._joints[name].max_speed for name in targets},
        )
        plan = plan_move(targets, sample.positions, speed)
        operation.assembly = assembly
        operation.targets = targets
        try:
            accepted = await graph.send_goal(
                assembly,
                request.operation_id,
                plan.joints,
                plan.positions,
                plan.duration,
            )
        except GraphUnavailable as error:
            self._close_session(str(error))
            return self._refuse(operation, ErrorCode.PROVIDER_UNAVAILABLE, str(error))
        if not accepted:
            return self._refuse(
                operation,
                ErrorCode.INTERNAL,
                f"'{trajectory_controller(assembly)}' refused the goal; the action protocol "
                "carries no reason, so see the controller's log",
            )
        self._emit(operation, OperationState.ACCEPTED)
        if self._graph is not graph:
            # The session ended while the goal request was out. The controller has the goal
            # and nobody is left to follow it.
            self._emit(
                operation,
                OperationState.OUTCOME_UNKNOWN,
                error=ErrorCode.PROVIDER_UNAVAILABLE,
                message="the connection was lost as the controller accepted the goal",
            )
            return None
        # A status update or even the result may have arrived before the goal response.
        self._apply_goal_status(operation)
        if operation.result is not None:
            self._begin_close(operation)
        return None

    def _expired(self, request: OperationRequest) -> bool:
        return request.valid_until is not None and request.valid_until <= self._clock()

    def _expire(self, operation: _Operation) -> None:
        self._emit(
            operation,
            OperationState.EXPIRED,
            error=ErrorCode.EXPIRED,
            message="the validity window has passed",
        )

    def _refuse(self, operation: _Operation, code: ErrorCode, message: str) -> None:
        self._emit(operation, OperationState.REJECTED, error=code, message=message)

    # What the graph reports. These run on the asyncio thread.

    def _on_joint_sample(self, sample: JointSample) -> None:
        self._sample = sample
        waiters, self._sample_waiters = self._sample_waiters, []
        for waiter in waiters:
            if not waiter.done():
                waiter.set_result(sample)

    def _on_goal_status(self, assembly: str, statuses: Sequence[tuple[UUID, int]]) -> None:
        foreign: set[UUID] = set()
        for goal_id, status in statuses:
            operation = self._operations.get(goal_id)
            if operation is not None:
                operation.goal_status = status
                self._apply_goal_status(operation)
            elif status in _UNFINISHED_GOAL:
                foreign.add(goal_id)
        # A goal that is not ours was sent straight to the controller by some other client
        # (HEW-ADR-0003, consequences). The contract has no channel to report it, so it is
        # logged, and it counts as a writer: the assembly is busy while it runs.
        for goal_id in foreign - self._foreign_goals.get(assembly, set()):
            _log.warning(
                "goal %s on '%s' was not issued by this provider",
                goal_id,
                trajectory_controller(assembly),
            )
            for mine in self._active():
                if mine.assembly == assembly and mine.preempted_by is None:
                    mine.preempted_by = goal_id
        self._foreign_goals[assembly] = foreign

    def _on_goal_result(self, goal_id: UUID, result: GoalResult) -> None:
        operation = self._operations.get(goal_id)
        if operation is None:
            return
        operation.result = result
        if operation.active:
            self._begin_close(operation)

    def _apply_goal_status(self, operation: _Operation) -> None:
        """Follow the goal to `running` or `cancelling`. The end comes from the result."""
        if not operation.active or operation.closing is not None or operation.goal_status is None:
            return
        state = state_from_goal_status(operation.goal_status)
        if state not in (OperationState.RUNNING, OperationState.CANCELLING):
            return
        if state is not operation.state and can_transition(operation.state, state):
            self._emit(operation, state, joints=operation.targets)

    # Finishing

    def _begin_close(self, operation: _Operation) -> asyncio.Task[None]:
        if operation.closing is None:
            operation.closing = asyncio.create_task(self._close(operation, time.monotonic()))
            self._tasks.add(operation.closing)
            operation.closing.add_done_callback(self._tasks.discard)
        return operation.closing

    async def _close(self, operation: _Operation, since: float) -> None:
        """Wait for the joints to stop, then record how the operation ended."""
        try:
            if not await self._settled(tuple(operation.targets), since):
                _log.warning(
                    "joints of operation %s had not settled after %g s",
                    operation.request.operation_id,
                    self._timing.settle_timeout,
                )
            if not operation.active:
                return
            state, code, message = self._outcome(operation)
        except Exception as error:
            _log.exception("closing an operation failed")
            state, code, message = OperationState.OUTCOME_UNKNOWN, ErrorCode.INTERNAL, repr(error)
            if not operation.active:
                return
        joints = tuple(operation.targets)
        if state is OperationState.COMPLETED and operation.state is OperationState.ACCEPTED:
            self._emit(
                operation,
                OperationState.RUNNING,
                message="inferred: the goal succeeded before any status update arrived",
                joints=joints,
            )
        if state is OperationState.CANCELLED and operation.state is OperationState.RUNNING:
            self._emit(
                operation,
                OperationState.CANCELLING,
                message=""
                if operation.cancel_requested
                else "the goal was cancelled by a client other than this provider",
                joints=joints,
            )
        known = state is not OperationState.OUTCOME_UNKNOWN
        self._emit(
            operation,
            state,
            error=code,
            message=message,
            joints=joints,
            evidence=self._info.position_evidence if known else None,
        )

    def _outcome(self, operation: _Operation) -> tuple[OperationState, ErrorCode | None, str]:
        """Read the end of an operation from the goal result and from what the provider did."""
        result = operation.result
        state = state_from_goal_status(result.status) if result else None
        if result is not None and state is OperationState.COMPLETED:
            return state, None, result.error_string
        if operation.disarmed:
            return OperationState.FAILED, ErrorCode.NOT_ARMED, operation.disarmed
        if result is None:
            return OperationState.OUTCOME_UNKNOWN, ErrorCode.INTERNAL, "the goal has no result"
        if state is OperationState.CANCELLED:
            return state, None, "motion stopped on request"
        if state is OperationState.FAILED:
            if operation.preempted_by is not None:
                return (
                    state,
                    ErrorCode.RESOURCE_BUSY,
                    f"the controller replaced this goal with goal {operation.preempted_by}, "
                    "which this provider did not issue",
                )
            return (
                state,
                failure_code(result.error_code),
                result.error_string or "the controller aborted the goal",
            )
        return (
            OperationState.OUTCOME_UNKNOWN,
            ErrorCode.INTERNAL,
            f"the action server reported goal status {result.status}: {result.error_string}",
        )

    async def _settled(self, joints: Sequence[str], since: float) -> bool:
        """Wait until two joint states in a row, both newer than `since`, show no motion.

        A goal result can overtake the joint state that shows its last step, and a
        cancelled goal moves for one more control cycle. Evidence read before the joints
        stop would describe the move, not its end.
        """
        deadline = time.monotonic() + self._timing.settle_timeout
        previous: JointSample | None = None
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or self._graph is None:
                return False
            waiter: asyncio.Future[JointSample | None] = asyncio.get_running_loop().create_future()
            self._sample_waiters.append(waiter)
            try:
                async with asyncio.timeout(remaining):
                    sample = await waiter
            except TimeoutError:
                return False
            if sample is None:
                return False
            if sample.received < since:
                continue
            if previous is not None and all(
                abs(sample.positions.get(name, math.nan) - previous.positions.get(name, math.nan))
                <= self._timing.settle_tolerance
                for name in joints
            ):
                return True
            previous = sample

    # Records and observations

    def _active(self) -> list[_Operation]:
        return [operation for operation in self._operations.values() if operation.active]

    def _require_assembly(self, assembly: str) -> RosGraph:
        graph = self._graph
        if graph is None:
            raise ProviderError(ErrorCode.PROVIDER_UNAVAILABLE, "the provider is not connected")
        if assembly not in self._assemblies:
            raise ProviderError(ErrorCode.UNKNOWN_TARGET, f"no assembly named {assembly}")
        return graph

    def _require_operation(self, operation_id: UUID) -> _Operation:
        operation = self._operations.get(operation_id)
        if operation is None or not operation.events:
            raise ProviderError(ErrorCode.UNKNOWN_OPERATION, f"no operation {operation_id}")
        return operation

    def _status(self, connected: bool, arm_states: dict[str, ArmState]) -> ProviderStatus:
        return ProviderStatus(
            connected=connected,
            session_id=self._session_id if connected else None,
            assemblies=tuple(
                AssemblyStatus(
                    name=assembly,
                    arm_state=arm_states.get(assembly, ArmState.UNKNOWN),
                    joints=tuple(joint.name for joint in joints),
                )
                for assembly, joints in self._assemblies.items()
            ),
        )

    def _emit(
        self,
        operation: _Operation,
        state: OperationState,
        *,
        error: ErrorCode | None = None,
        message: str = "",
        joints: Iterable[str] = (),
        evidence: ValueKind | None = None,
    ) -> None:
        last = operation.events[-1] if operation.events else None
        if not can_transition(last.state if last else None, state):
            _log.warning(
                "dropped '%s' for operation %s: it may not follow '%s'",
                state.value,
                operation.request.operation_id,
                last.state.value if last else "the start",
            )
            return
        at = self._clock()
        if last is not None and at < last.at:
            at = last.at
        event = OperationEvent(
            operation_id=operation.request.operation_id,
            state=state,
            at=at,
            session_id=self._session_id,
            error=error,
            message=message,
            observations=tuple(self._observation(name) for name in joints),
            evidence=evidence,
        )
        operation.events.append(event)
        operation.last_event = time.monotonic()
        _log.info(
            "operation %s is %s",
            event.operation_id,
            state.value,
            extra={
                "operation_id": str(event.operation_id),
                "trace_id": operation.request.trace_id,
                "session_id": self._session_id,
                "state": state.value,
                "error": error.value if error else None,
            },
        )
        self._wake()

    def _wake(self) -> None:
        """Tell every `watch` that something changed."""
        self._changed.set()
        self._changed = asyncio.Event()

    def _observation(self, name: str) -> Observation:
        sample = self._sample if self._graph is not None else None
        value = sample.positions.get(name) if sample else None
        if sample is None or value is None or not math.isfinite(value):
            return Observation(
                name=f"{name}.position",
                value=None,
                unit=Unit.RADIAN,
                kind=ValueKind.UNKNOWN,
                observed_at=self._clock(),
                source=_ID,
            )
        return Observation(
            name=f"{name}.position",
            value=value,
            unit=Unit.RADIAN,
            kind=self._info.position_evidence,
            observed_at=sample.stamp,
            source=_ID,
        )
