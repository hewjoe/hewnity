"""The episode index: one episode per operation (HEW-ADR-0008)."""

from collections.abc import Iterable, Sequence
from datetime import datetime
from uuid import UUID

from hewnity_contracts import OperationEvent, OperationRequest, OperationState

from .models import Episode, RecordingInfo, Revisions


def histories(events: Iterable[OperationEvent]) -> dict[UUID, list[OperationEvent]]:
    """Each operation's events in the order written, through its first terminal event."""
    by_operation: dict[UUID, list[OperationEvent]] = {}
    for event in events:
        history = by_operation.setdefault(event.operation_id, [])
        if not (history and history[-1].terminal):
            history.append(event)
    return by_operation


def span(request: OperationRequest, history: Sequence[OperationEvent]) -> tuple[datetime, datetime]:
    """When an episode starts and ends: its first and last event, on the provider's clock.

    The request's `issued_at` is the issuer's clock and may be long before acceptance, so
    it stands in only when the recording holds no event for the operation.
    """
    if not history:
        return request.issued_at, request.issued_at
    return history[0].at, history[-1].at


def index_episodes(
    info: RecordingInfo,
    requests: Iterable[OperationRequest],
    events: Iterable[OperationEvent],
) -> tuple[Episode, ...]:
    """Build one episode per operation ID, in the order the requests were written.

    A resubmitted operation ID never executes twice, so it never makes a second episode.
    """
    revisions = Revisions(
        provider=f"{info.provider_id}@{info.provider_version}",
        contracts=info.contract_version,
        recorder=f"hewnity-data@{info.recorder_version}",
    )
    by_operation = histories(events)
    episodes: dict[UUID, Episode] = {}
    for request in requests:
        if request.operation_id in episodes:
            continue
        history = by_operation.get(request.operation_id, [])
        start, end = span(request, history)
        last = history[-1] if history and history[-1].terminal else None
        episodes[request.operation_id] = Episode(
            episode_id=request.operation_id,
            robot_id=info.robot_id,
            target=info.target,
            capability=request.capability,
            task=request.task,
            principal=request.principal,
            outcome=OperationState.OUTCOME_UNKNOWN if last is None else last.state,
            outcome_recorded=last is not None,
            evidence=None if last is None else last.evidence,
            error=None if last is None else last.error,
            message="" if last is None else last.message,
            revisions=revisions,
            trace_id=request.trace_id,
            t_start=start,
            duration_s=(end - start).total_seconds(),
        )
    return tuple(episodes.values())
