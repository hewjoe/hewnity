"""Writes the operation record: each supervisor decision and each event, with its time.

Every write is also logged, with the operation and trace IDs on the log record.
"""

import logging
from uuid import UUID

from hewnity_contracts import ErrorCode, OperationEvent, OperationRequest, OperationState

from .clock import Clock
from .errors import SupervisorError
from .grants import Grant
from .logs import about, say
from .principals import SUPERVISOR_PRINCIPAL, Caller
from .record import Check, Decision, EventSource, OperationRecord, Reported, Step
from .store import OperationStore

_UNHAPPY = frozenset(
    {
        OperationState.REJECTED,
        OperationState.EXPIRED,
        OperationState.FAILED,
        OperationState.OUTCOME_UNKNOWN,
    }
)
_REFUSALS = frozenset({Step.REFUSED, Step.CANCEL_REFUSED, Step.LOST_TRACK})


class Journal:
    def __init__(self, store: OperationStore, clock: Clock) -> None:
        self._store = store
        self._clock = clock

    def require(self, operation_id: UUID) -> OperationRecord:
        record = self._store.get(operation_id)
        if record is None:
            raise SupervisorError(ErrorCode.UNKNOWN_OPERATION, f"no operation {operation_id}")
        return record

    def begin(self, request: OperationRequest) -> None:
        self._store.begin(request)

    def decide(
        self,
        request: OperationRequest,
        step: Step,
        caller: Caller | None = None,
        *,
        checks: tuple[Check, ...] = (),
        grant: Grant | None = None,
        note: str = "",
        error: ErrorCode | None = None,
    ) -> None:
        """Write one decision. With no caller, it is recorded as the supervisor's own."""
        principal = SUPERVISOR_PRINCIPAL if caller is None else caller.principal
        surface = None if caller is None else caller.surface
        self._store.append(
            request.operation_id,
            Decision(
                step=step,
                at=self._clock.now(),
                principal=principal,
                surface=surface,
                checks=checks,
                grant=grant,
                note=note,
            ),
        )
        say(
            logging.WARNING if step in _REFUSALS else logging.INFO,
            step.value,
            **about(request),
            principal=principal,
            surface=surface,
            requested_by=request.principal,
            error=None if error is None else error.value,
        )

    def report(
        self,
        request: OperationRequest,
        event: OperationEvent,
        source: EventSource,
        *,
        progress: bool = False,
    ) -> None:
        """Write one operation event, and who produced it."""
        self._store.append(request.operation_id, Reported(source=source, event=event))
        if progress:
            level = logging.DEBUG
        elif event.state in _UNHAPPY:
            level = logging.WARNING
        else:
            level = logging.INFO
        say(
            level,
            "state",
            **about(request),
            state=event.state.value,
            source=source.value,
            error=None if event.error is None else event.error.value,
            evidence=None if event.evidence is None else event.evidence.value,
        )

    def close_unfinished(self) -> None:
        """Report every operation an earlier process left unfinished as `outcome_unknown`.

        A new supervisor does this once, before it serves anything. Nothing is sent to
        the provider: an unfinished operation is never resumed (ground rule 1).
        """
        for record in self._store.records():
            if record.terminal:
                continue
            last = "none" if record.state is None else record.state.value
            why = (
                "the supervisor stopped before this operation ended, and did not resume it"
                f" (last recorded state: {last})"
            )
            request = record.request
            self.decide(request, Step.LOST_TRACK, note=why)
            self.report(
                request,
                OperationEvent(
                    operation_id=request.operation_id,
                    state=OperationState.OUTCOME_UNKNOWN,
                    at=self._clock.now(),
                    message=why,
                ),
                EventSource.SUPERVISOR,
            )
