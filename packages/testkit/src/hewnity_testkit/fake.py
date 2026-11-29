"""An in-memory provider with virtual time and scripted faults. It needs no ROS.

Time moves only through `advance`. Each call is one control tick:

1. A cancel requested since the last tick takes effect first. The joint stops where it is.
2. An accepted operation whose validity window has passed expires without moving.
3. Joints step toward their targets. An operation completes when all have arrived.

So a cancel that arrives before the next tick always wins over completion in that tick.
"""

import asyncio
import math
from collections.abc import AsyncIterator, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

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
)

from .clock import ManualClock

_ARRIVED = 1e-9
_SOURCE = "fake"
_VERSION = "0.1.0"


@dataclass(frozen=True)
class FakeJoint:
    """A simulated joint. Positions are radians; speed is radians per second."""

    name: str
    lower: float
    upper: float
    max_speed: float = 1.0
    initial: float = 0.0


@dataclass(frozen=True)
class _Refusal:
    state: OperationState
    code: ErrorCode
    message: str


@dataclass(frozen=True)
class _Plan:
    targets: dict[str, float]
    speed: float


@dataclass
class _Operation:
    request: OperationRequest
    events: list[OperationEvent] = field(default_factory=list[OperationEvent])
    targets: dict[str, float] = field(default_factory=dict[str, float])
    speed: float = 0.0
    cancel_requested: bool = False
    stalled_for: float = 0.0

    @property
    def state(self) -> OperationState:
        return self.events[-1].state

    @property
    def terminal(self) -> bool:
        return self.state in TERMINAL_STATES


def _approach(current: float, target: float, step: float) -> float:
    if abs(target - current) <= step:
        return target
    return current + math.copysign(step, target - current)


class FakeProvider:
    """Implements the provider contract against simulated joints."""

    def __init__(
        self,
        *,
        robot_id: str,
        joints: Sequence[FakeJoint],
        clock: ManualClock,
        default_speed: float = 0.5,
        stall_timeout: float = 2.0,
    ) -> None:
        if not joints:
            raise ValueError("a provider needs at least one joint")
        self._robot_id = robot_id
        self._joints = {joint.name: joint for joint in joints}
        self._clock = clock
        self._default_speed = default_speed
        self._stall_timeout = stall_timeout
        self._positions = {joint.name: joint.initial for joint in joints}
        self._armed = {assembly_of(joint.name): False for joint in joints}
        self._stalled: set[str] = set()
        self._operations: dict[UUID, _Operation] = {}
        self._connected = False
        self._session_count = 0
        self._session_id: str | None = None
        self._changed = asyncio.Condition()

    # The provider contract

    @property
    def info(self) -> ProviderInfo:
        return ProviderInfo(
            id=_SOURCE,
            version=_VERSION,
            target=Target.FAKE,
            robot_id=self._robot_id,
            capabilities=("joint.move",),
            position_evidence=ValueKind.SIMULATED,
        )

    async def start(self) -> None:
        self._open_session()
        await self._notify()

    async def stop(self) -> None:
        self._close_session("the provider was stopped")
        await self._notify()

    async def status(self) -> ProviderStatus:
        return ProviderStatus(
            connected=self._connected,
            session_id=self._session_id,
            assemblies=tuple(
                AssemblyStatus(
                    name=assembly,
                    arm_state=self._arm_state(assembly),
                    joints=tuple(name for name in self._joints if assembly_of(name) == assembly),
                )
                for assembly in self._armed
            ),
        )

    async def arm(self, assembly: str) -> None:
        self._require_assembly(assembly)
        self._armed[assembly] = True
        await self._notify()

    async def disarm(self, assembly: str) -> None:
        self._require_assembly(assembly)
        self._armed[assembly] = False
        for operation in self._unfinished():
            if any(assembly_of(name) == assembly for name in operation.targets):
                self._emit(
                    operation,
                    OperationState.FAILED,
                    error=ErrorCode.NOT_ARMED,
                    message=f"{assembly} was disarmed during execution",
                    joints=operation.targets,
                    evidence=ValueKind.SIMULATED,
                )
        await self._notify()

    async def submit(self, request: OperationRequest) -> OperationEvent:
        existing = self._operations.get(request.operation_id)
        if existing is not None:
            return existing.events[-1]

        decision = self._decide(request)
        operation = _Operation(request=request)
        self._operations[request.operation_id] = operation
        if isinstance(decision, _Refusal):
            self._emit(operation, decision.state, error=decision.code, message=decision.message)
        else:
            operation.targets = decision.targets
            operation.speed = decision.speed
            self._emit(operation, OperationState.ACCEPTED)
        await self._notify()
        return operation.events[-1]

    async def cancel(self, operation_id: UUID) -> None:
        operation = self._require_operation(operation_id)
        if operation.terminal or operation.cancel_requested:
            return
        operation.cancel_requested = True
        self._emit(operation, OperationState.CANCELLING, joints=operation.targets)
        await self._notify()

    async def history(self, operation_id: UUID) -> Sequence[OperationEvent]:
        return tuple(self._require_operation(operation_id).events)

    async def watch(self, operation_id: UUID) -> AsyncIterator[OperationEvent]:
        operation = self._require_operation(operation_id)
        seen = 0
        while True:
            while seen < len(operation.events):
                event = operation.events[seen]
                seen += 1
                yield event
                if event.terminal:
                    return
            async with self._changed:
                await self._changed.wait_for(lambda seen=seen: seen < len(operation.events))

    async def observe(self) -> Sequence[Observation]:
        if not self._connected:
            now = self._clock.now()
            return tuple(self._unknown(name, now) for name in self._joints)
        return tuple(self._observation(name) for name in self._joints)

    # Virtual time and faults. These are not part of the provider contract.

    async def advance(self, seconds: float) -> None:
        """Run one control tick of the given length."""
        tick_start = self._clock.now()
        self._clock.advance(seconds)
        if self._connected:
            for operation in self._unfinished():
                self._step(operation, seconds, tick_start)
        await self._notify()

    async def disconnect(self) -> None:
        """Lose the connection. Unfinished operations end as `outcome_unknown`."""
        if self._connected:
            self._close_session("the connection was lost")
            await self._notify()

    async def reconnect(self) -> None:
        """Open a new session. It starts disarmed and resumes nothing."""
        if not self._connected:
            self._open_session()
            await self._notify()

    async def stall(self, joint: str) -> None:
        """Make a joint stop responding to commands."""
        if joint not in self._joints:
            raise ProviderError(ErrorCode.UNKNOWN_TARGET, f"no joint named {joint}")
        self._stalled.add(joint)

    async def release(self, joint: str) -> None:
        self._stalled.discard(joint)

    # Internals

    def _open_session(self) -> None:
        self._session_count += 1
        self._session_id = f"{_SOURCE}-{self._session_count}"
        self._connected = True
        for assembly in self._armed:
            self._armed[assembly] = False

    def _close_session(self, reason: str) -> None:
        for operation in self._unfinished():
            self._emit(
                operation,
                OperationState.OUTCOME_UNKNOWN,
                error=ErrorCode.PROVIDER_UNAVAILABLE,
                message=reason,
            )
        self._connected = False
        self._session_id = None
        for assembly in self._armed:
            self._armed[assembly] = False

    def _arm_state(self, assembly: str) -> ArmState:
        if not self._connected:
            return ArmState.UNKNOWN
        return ArmState.ARMED if self._armed[assembly] else ArmState.DISARMED

    def _unfinished(self) -> list[_Operation]:
        return [operation for operation in self._operations.values() if not operation.terminal]

    def _busy_joints(self) -> set[str]:
        return {name for operation in self._unfinished() for name in operation.targets}

    def _require_assembly(self, assembly: str) -> None:
        if not self._connected:
            raise ProviderError(ErrorCode.PROVIDER_UNAVAILABLE, "the provider is not connected")
        if assembly not in self._armed:
            raise ProviderError(ErrorCode.UNKNOWN_TARGET, f"no assembly named {assembly}")

    def _require_operation(self, operation_id: UUID) -> _Operation:
        operation = self._operations.get(operation_id)
        if operation is None:
            raise ProviderError(ErrorCode.UNKNOWN_OPERATION, f"no operation {operation_id}")
        return operation

    def _decide(self, request: OperationRequest) -> _Refusal | _Plan:
        rejected = OperationState.REJECTED
        if not self._connected:
            return _Refusal(
                rejected, ErrorCode.PROVIDER_UNAVAILABLE, "the provider is not connected"
            )
        if request.robot_id != self._robot_id:
            return _Refusal(
                rejected,
                ErrorCode.WRONG_ROBOT,
                f"this provider serves {self._robot_id}, not {request.robot_id}",
            )
        if not isinstance(request, JointMoveRequest):
            return _Refusal(
                rejected,
                ErrorCode.UNSUPPORTED,
                f"the fake provider does not support {request.capability}",
            )
        if request.valid_until is not None and request.valid_until <= self._clock.now():
            return _Refusal(
                OperationState.EXPIRED, ErrorCode.EXPIRED, "the validity window has passed"
            )

        targets = dict(request.args.targets)
        unknown = sorted(set(targets) - set(self._joints))
        if unknown:
            return _Refusal(
                rejected, ErrorCode.UNKNOWN_TARGET, f"no joint named {', '.join(unknown)}"
            )
        for name, target in targets.items():
            joint = self._joints[name]
            if not joint.lower <= target <= joint.upper:
                return _Refusal(
                    rejected,
                    ErrorCode.OUT_OF_RANGE,
                    f"{name} allows {joint.lower} to {joint.upper} rad; asked for {target}",
                )
        disarmed = sorted({assembly_of(n) for n in targets if not self._armed[assembly_of(n)]})
        if disarmed:
            return _Refusal(rejected, ErrorCode.NOT_ARMED, f"{', '.join(disarmed)} is disarmed")
        busy = sorted(set(targets) & self._busy_joints())
        if busy:
            return _Refusal(
                rejected,
                ErrorCode.RESOURCE_BUSY,
                f"{', '.join(busy)} is in use by another operation",
            )

        requested = request.args.max_speed
        speed = min(
            self._default_speed if requested is None else requested,
            *(self._joints[name].max_speed for name in targets),
        )
        return _Plan(targets=targets, speed=speed)

    def _step(self, operation: _Operation, seconds: float, tick_start: datetime) -> None:
        joints = tuple(operation.targets)
        simulated = ValueKind.SIMULATED

        if operation.cancel_requested:
            self._emit(
                operation,
                OperationState.CANCELLED,
                message="motion stopped on request",
                joints=joints,
                evidence=simulated,
            )
            return

        valid_until = operation.request.valid_until
        if (
            operation.state is OperationState.ACCEPTED
            and valid_until is not None
            and valid_until <= tick_start
        ):
            self._emit(
                operation,
                OperationState.EXPIRED,
                error=ErrorCode.EXPIRED,
                message="the validity window passed before execution",
            )
            return

        if operation.state is OperationState.ACCEPTED:
            self._emit(operation, OperationState.RUNNING, joints=joints)

        blocked: list[str] = []
        for name, target in operation.targets.items():
            if name in self._stalled:
                if abs(self._positions[name] - target) > _ARRIVED:
                    blocked.append(name)
                continue
            self._positions[name] = _approach(
                self._positions[name], target, operation.speed * seconds
            )

        arrived = all(
            abs(self._positions[name] - target) <= _ARRIVED
            for name, target in operation.targets.items()
        )
        if arrived:
            self._emit(operation, OperationState.COMPLETED, joints=joints, evidence=simulated)
            return

        if blocked:
            operation.stalled_for += seconds
            if operation.stalled_for >= self._stall_timeout:
                self._emit(
                    operation,
                    OperationState.FAILED,
                    error=ErrorCode.STALLED,
                    message=f"{', '.join(blocked)} stopped short of its target",
                    joints=joints,
                    evidence=simulated,
                )
                return

        self._emit(operation, OperationState.RUNNING, joints=joints)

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
        operation.events.append(
            OperationEvent(
                operation_id=operation.request.operation_id,
                state=state,
                at=self._clock.now(),
                session_id=self._session_id,
                error=error,
                message=message,
                observations=tuple(self._observation(name) for name in joints),
                evidence=evidence,
            )
        )

    def _observation(self, name: str) -> Observation:
        return Observation(
            name=f"{name}.position",
            value=self._positions[name],
            unit=Unit.RADIAN,
            kind=ValueKind.SIMULATED,
            observed_at=self._clock.now(),
            source=_SOURCE,
        )

    def _unknown(self, name: str, now: datetime) -> Observation:
        return Observation(
            name=f"{name}.position",
            value=None,
            unit=Unit.RADIAN,
            kind=ValueKind.UNKNOWN,
            observed_at=now,
            source=_SOURCE,
        )

    async def _notify(self) -> None:
        async with self._changed:
            self._changed.notify_all()
