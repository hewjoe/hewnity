"""The operation record: the request, every event, and the supervisor's own decisions.

One record answers "why did this happen?" for one operation. It is what `hewnity why`
prints and what `hewnity ops show --json` returns.
"""

from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from hewnity_contracts import (
    TERMINAL_STATES,
    Contract,
    OperationEvent,
    OperationRequest,
    OperationState,
    PrincipalId,
)
from pydantic import AwareDatetime, Field

from .grants import Grant
from .principals import Surface


class Step(StrEnum):
    """What the supervisor did, or was asked to do, at one point in an operation."""

    REQUESTED = "requested"  # a principal asked, through a surface
    VALIDATED = "validated"  # every supervisor check passed
    REFUSED = "refused"  # a supervisor check failed; a rejected event follows
    DISPATCHED = "dispatched"  # handed to the provider
    CANCEL = "cancel"  # a principal asked to cancel, and may
    CANCEL_REFUSED = "cancel_refused"  # a principal asked to cancel, and may not
    LOST_TRACK = "lost_track"  # the supervisor can no longer follow the operation


class Check(Contract):
    """One thing the supervisor checked, and what it found."""

    name: str
    ok: bool
    detail: str


class Decision(Contract):
    """One supervisor decision, with its time."""

    kind: Literal["decision"] = "decision"
    step: Step
    at: AwareDatetime
    principal: PrincipalId = Field(
        description="Who asked, for a request or a cancel. Otherwise the supervisor itself."
    )
    surface: Surface | None = None
    checks: tuple[Check, ...] = ()
    grant: Grant | None = Field(
        default=None, description="The grant the request ran under, as it stood then."
    )
    note: str = ""


class EventSource(StrEnum):
    PROVIDER = "provider"  # reported by the provider that executed the operation
    SUPERVISOR = "supervisor"  # decided by the supervisor; the provider never saw it


class Reported(Contract):
    """One operation event, and who produced it."""

    kind: Literal["event"] = "event"
    source: EventSource
    event: OperationEvent


Entry = Annotated[Decision | Reported, Field(discriminator="kind")]
Request = Annotated[OperationRequest, Field(discriminator="capability")]


class OperationRecord(Contract):
    """Everything known about one operation, in the order it happened."""

    request: Request
    entries: tuple[Entry, ...] = ()

    @property
    def operation_id(self) -> UUID:
        return self.request.operation_id

    @property
    def trace_id(self) -> str | None:
        return self.request.trace_id

    @property
    def events(self) -> tuple[OperationEvent, ...]:
        return tuple(entry.event for entry in self.entries if isinstance(entry, Reported))

    @property
    def decisions(self) -> tuple[Decision, ...]:
        return tuple(entry for entry in self.entries if isinstance(entry, Decision))

    @property
    def last_event(self) -> OperationEvent | None:
        for entry in reversed(self.entries):
            if isinstance(entry, Reported):
                return entry.event
        return None

    @property
    def state(self) -> OperationState | None:
        """The latest state, or `None` before the first event."""
        last = self.last_event
        return None if last is None else last.state

    @property
    def terminal(self) -> bool:
        return self.state in TERMINAL_STATES

    @property
    def dispatched(self) -> bool:
        """Whether the request was handed to the provider."""
        return any(decision.step is Step.DISPATCHED for decision in self.decisions)

    @property
    def surface(self) -> str | None:
        """The surface the request came through."""
        for decision in self.decisions:
            if decision.step is Step.REQUESTED:
                return decision.surface
        return None

    @property
    def granted_by(self) -> str | None:
        """The operator whose grant the request ran under, if it needed one."""
        for decision in self.decisions:
            if decision.step is Step.VALIDATED and decision.grant is not None:
                return decision.grant.granted_by
        return None
