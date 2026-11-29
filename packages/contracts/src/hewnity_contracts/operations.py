"""Operations: one request, its states, and the events that report them.

An operation is a ROS 2 action goal with three extra states (HEW-ADR-0003). The
operation ID is the goal UUID.
"""

from collections.abc import Iterable, Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Any, Literal, Self
from uuid import UUID, uuid4

from pydantic import AwareDatetime, Field, TypeAdapter, model_validator

from .base import Contract
from .capabilities import JointMoveArgs, NavigateToArgs
from .errors import ErrorCode
from .names import PrincipalId, RobotId
from .values import Observation, ValueKind


class OperationState(StrEnum):
    ACCEPTED = "accepted"
    RUNNING = "running"
    CANCELLING = "cancelling"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    FAILED = "failed"
    REJECTED = "rejected"  # refused before dispatch, with a reason code
    EXPIRED = "expired"  # the validity window passed before execution
    OUTCOME_UNKNOWN = "outcome_unknown"  # the connection or process was lost during execution


TERMINAL_STATES: frozenset[OperationState] = frozenset(
    {
        OperationState.COMPLETED,
        OperationState.CANCELLED,
        OperationState.FAILED,
        OperationState.REJECTED,
        OperationState.EXPIRED,
        OperationState.OUTCOME_UNKNOWN,
    }
)

INITIAL_STATES: frozenset[OperationState] = frozenset(
    {OperationState.ACCEPTED, OperationState.REJECTED, OperationState.EXPIRED}
)

_NEXT: Mapping[OperationState, frozenset[OperationState]] = MappingProxyType(
    {
        OperationState.ACCEPTED: frozenset(
            {
                OperationState.RUNNING,
                OperationState.CANCELLING,
                OperationState.CANCELLED,
                OperationState.EXPIRED,
                OperationState.FAILED,
                OperationState.OUTCOME_UNKNOWN,
            }
        ),
        OperationState.RUNNING: frozenset(
            {
                OperationState.RUNNING,  # a progress update
                OperationState.CANCELLING,
                OperationState.COMPLETED,
                OperationState.FAILED,
                OperationState.OUTCOME_UNKNOWN,
            }
        ),
        OperationState.CANCELLING: frozenset(
            {
                OperationState.CANCELLED,
                OperationState.COMPLETED,  # it finished before the cancel took effect
                OperationState.FAILED,
                OperationState.OUTCOME_UNKNOWN,
            }
        ),
    }
)


def can_transition(current: OperationState | None, new: OperationState) -> bool:
    """Say whether `new` may follow `current`. `None` means no event yet."""
    if current is None:
        return new in INITIAL_STATES
    return new in _NEXT.get(current, frozenset())


def check_history(states: Iterable[OperationState]) -> None:
    """Raise `ValueError` at the first state that may not follow the one before it."""
    current: OperationState | None = None
    for state in states:
        if not can_transition(current, state):
            before = "the start" if current is None else current.value
            raise ValueError(f"'{state.value}' may not follow {before}")
        current = state


_GOAL_STATUS: Mapping[int, OperationState] = MappingProxyType(
    {
        1: OperationState.ACCEPTED,
        2: OperationState.RUNNING,
        3: OperationState.CANCELLING,
        4: OperationState.COMPLETED,
        5: OperationState.CANCELLED,
        6: OperationState.FAILED,
    }
)


def state_from_goal_status(code: int) -> OperationState:
    """Map an `action_msgs/GoalStatus` code. Zero and unlisted codes are unknown outcomes."""
    return _GOAL_STATUS.get(code, OperationState.OUTCOME_UNKNOWN)


class OperationEnvelope(Contract):
    """The fields every operation request carries, whatever the capability."""

    operation_id: UUID = Field(
        default_factory=uuid4,
        description="Also the ROS 2 goal ID. Resubmitting the same ID never executes twice.",
    )
    robot_id: RobotId
    principal: PrincipalId
    issued_at: AwareDatetime
    valid_until: AwareDatetime | None = Field(
        default=None, description="Execution must not begin after this time."
    )
    task: str = Field(default="", description="What this is for, in words. Becomes episode text.")
    trace_id: str | None = None

    @model_validator(mode="after")
    def _window_is_ordered(self) -> Self:
        if self.valid_until is not None and self.valid_until <= self.issued_at:
            raise ValueError("valid_until must be later than issued_at")
        return self


class JointMoveRequest(OperationEnvelope):
    capability: Literal["joint.move"] = "joint.move"
    args: JointMoveArgs


class NavigateToRequest(OperationEnvelope):
    capability: Literal["navigation.go_to"] = "navigation.go_to"
    args: NavigateToArgs


OperationRequest = JointMoveRequest | NavigateToRequest

_REQUEST_ADAPTER: TypeAdapter[OperationRequest] = TypeAdapter(
    Annotated[JointMoveRequest | NavigateToRequest, Field(discriminator="capability")]
)


def parse_operation_request(data: Any) -> OperationRequest:
    """Validate a request from plain data, choosing the model by its `capability`."""
    return _REQUEST_ADAPTER.validate_python(data)


def parse_operation_request_json(data: str | bytes) -> OperationRequest:
    return _REQUEST_ADAPTER.validate_json(data)


def operation_request_json_schema() -> dict[str, Any]:
    return _REQUEST_ADAPTER.json_schema()


class OperationEvent(Contract):
    """One state change or progress update for an operation."""

    operation_id: UUID
    state: OperationState
    at: AwareDatetime
    session_id: str | None = Field(
        default=None, description="The provider session the event belongs to."
    )
    error: ErrorCode | None = None
    message: str = ""
    observations: tuple[Observation, ...] = ()
    evidence: ValueKind | None = Field(
        default=None, description="The kind of value that supports this outcome."
    )

    @model_validator(mode="after")
    def _outcome_is_explained(self) -> Self:
        needs_error = {OperationState.REJECTED, OperationState.EXPIRED, OperationState.FAILED}
        if self.state in needs_error and self.error is None:
            raise ValueError(f"a '{self.state.value}' event needs an error code")
        if self.state is OperationState.COMPLETED:
            if self.error is not None:
                raise ValueError("a 'completed' event carries no error code")
            if self.evidence is None or self.evidence is ValueKind.UNKNOWN:
                raise ValueError("a 'completed' event must say what evidence supports it")
        return self

    @property
    def terminal(self) -> bool:
        return self.state in TERMINAL_STATES
