"""Turn an operation record into the timeline `hewnity why` prints (interface sketch 2).

This is a human surface, so angles are shown in degrees. The record keeps radians.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from hewnity_contracts import (
    JointMoveRequest,
    Observation,
    OperationEvent,
    OperationRequest,
    Unit,
    rad_to_deg,
)

from .record import Decision, OperationRecord, Step

_LABELS = {Step.CANCEL_REFUSED: "cancel"}


@dataclass(frozen=True)
class TimelineLine:
    at: datetime
    label: str
    detail: str

    def __str__(self) -> str:
        time = f"{self.at:%H:%M:%S}.{self.at.microsecond // 1000:03d}"
        return f"{time}  {self.label:<10}  {self.detail}"


def timeline(record: OperationRecord, *, every_event: bool = False) -> tuple[TimelineLine, ...]:
    """The supervisor's decisions and the outcome, in order.

    Progress events are left out unless `every_event` is set.
    """
    lines: list[TimelineLine] = []
    for entry in record.entries:
        if isinstance(entry, Decision):
            label = _LABELS.get(entry.step, entry.step.value)
            lines.append(TimelineLine(entry.at, label, _decision(record.request, entry)))
        elif every_event or entry.event.terminal:
            event = entry.event
            lines.append(TimelineLine(event.at, event.state.value, _event(event)))
    return tuple(lines)


def format_timeline(record: OperationRecord, *, every_event: bool = False) -> str:
    return "\n".join(str(line) for line in timeline(record, every_event=every_event))


def _decision(request: OperationRequest, decision: Decision) -> str:
    who = decision.principal
    if decision.surface is not None:
        who = f"{who} via {decision.surface}"
    match decision.step:
        case Step.REQUESTED:
            return _join((f"{who} · {request.capability} {_arguments(request)}", decision.note))
        case Step.VALIDATED:
            return _join(check.detail for check in decision.checks)
        case Step.REFUSED:
            return _join(check.detail for check in decision.checks if not check.ok)
        case Step.DISPATCHED:
            return f"{decision.note} · goal {str(request.operation_id)[:4]}…"
        case Step.CANCEL:
            return _join((f"requested by {who}", decision.note))
        case Step.CANCEL_REFUSED:
            return _join((f"refused for {who}", *(check.detail for check in decision.checks)))
        case Step.LOST_TRACK:
            return decision.note


def _event(event: OperationEvent) -> str:
    parts = [event.error.value if event.error else "", event.message]
    if event.terminal and event.observations:
        parts.append("final " + ", ".join(_observed(o) for o in event.observations))
    elif event.evidence is not None:
        parts.append(f"evidence: {event.evidence.value}")
    return _join(parts)


def _arguments(request: OperationRequest) -> str:
    if not isinstance(request, JointMoveRequest):
        return request.args.model_dump_json()
    targets = ", ".join(f"{joint} {_degrees(to)}" for joint, to in request.args.targets.items())
    if request.args.max_speed is None:
        return targets
    return f"{targets} at {_degrees(request.args.max_speed)}/s"


def _observed(observation: Observation) -> str:
    name = observation.name.removesuffix(".position")
    if observation.value is None:
        return f"{name} unknown"
    if observation.unit is Unit.RADIAN:
        return f"{name} {_degrees(observation.value)} ({observation.kind.value})"
    return f"{name} {observation.value:g} {observation.unit.value} ({observation.kind.value})"


def _degrees(radians: float) -> str:
    text = f"{rad_to_deg(radians):.1f}".removesuffix(".0")
    return f"{'0' if text == '-0' else text}°"


def _join(parts: Iterable[str]) -> str:
    return " · ".join(part for part in parts if part)
