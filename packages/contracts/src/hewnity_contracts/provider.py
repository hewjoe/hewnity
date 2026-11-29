"""The provider interface: what executes operations for a robot (HEW-ADR-0003)."""

from collections.abc import AsyncIterator, Sequence
from enum import StrEnum
from typing import Protocol, Self, runtime_checkable
from uuid import UUID

from pydantic import model_validator

from .base import Contract
from .names import AssemblyName, CapabilityName, JointName, RobotId
from .operations import OperationEvent, OperationRequest
from .values import Observation, ValueKind


class Target(StrEnum):
    """What a profile runs against (HEW-ADR-0007)."""

    FAKE = "fake"  # in-process Python, no ROS, scripted faults
    MOCK = "mock"  # a real ROS 2 graph with mock hardware
    SIM = "sim"  # a real ROS 2 graph with a physics simulator
    HARDWARE = "hardware"  # a real ROS 2 graph with a real driver
    REPLAY = "replay"  # a recording played back read-only


VIRTUAL_TARGETS: frozenset[Target] = frozenset(
    {Target.FAKE, Target.MOCK, Target.SIM, Target.REPLAY}
)


class ArmState(StrEnum):
    DISARMED = "disarmed"  # observable; commands are refused
    ARMED = "armed"
    UNKNOWN = "unknown"  # the provider is not connected


class AssemblyStatus(Contract):
    name: AssemblyName
    arm_state: ArmState
    joints: tuple[JointName, ...]


class ProviderStatus(Contract):
    connected: bool
    session_id: str | None
    assemblies: tuple[AssemblyStatus, ...]

    @model_validator(mode="after")
    def _connection_has_a_session(self) -> Self:
        if self.connected != (self.session_id is not None):
            raise ValueError("session_id is set exactly when the provider is connected")
        return self


class ProviderInfo(Contract):
    id: str
    version: str
    target: Target
    robot_id: RobotId
    capabilities: tuple[CapabilityName, ...]
    position_evidence: ValueKind

    @model_validator(mode="after")
    def _virtual_targets_only_simulate(self) -> Self:
        if self.target in VIRTUAL_TARGETS and self.position_evidence is not ValueKind.SIMULATED:
            raise ValueError("a virtual target can only offer simulated evidence")
        return self


@runtime_checkable
class Provider(Protocol):
    """Executes operations for one robot.

    Rules every provider keeps:

    - `start` connects and leaves every assembly disarmed. Nothing moves.
    - `submit` never raises for a refusal. It returns the first event, which is
      `accepted`, `rejected`, or `expired`. The same operation ID is never executed twice.
    - `cancel` is a request. Confirmation arrives as a `cancelled` event.
    - Losing the connection ends unfinished operations as `outcome_unknown`. A new
      session starts disarmed and resumes nothing.
    """

    @property
    def info(self) -> ProviderInfo: ...

    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    async def status(self) -> ProviderStatus: ...

    async def arm(self, assembly: str) -> None: ...

    async def disarm(self, assembly: str) -> None: ...

    async def submit(self, request: OperationRequest) -> OperationEvent: ...

    async def cancel(self, operation_id: UUID) -> None: ...

    async def history(self, operation_id: UUID) -> Sequence[OperationEvent]: ...

    def watch(self, operation_id: UUID) -> AsyncIterator[OperationEvent]: ...

    async def observe(self) -> Sequence[Observation]: ...
