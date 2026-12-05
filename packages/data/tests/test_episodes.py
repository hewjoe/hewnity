"""The episode index: one episode per operation, with the outcome the events establish."""

import io
from uuid import UUID

import pytest
from hewnity_contracts import ErrorCode, OperationState, Target, ValueKind
from hewnity_data import Recorder, Recording, Revisions
from hewnity_data.layout import to_ns
from mcap.reader import make_reader

from .support import (
    CANCELLED,
    COMPLETED,
    EXPIRED,
    FAILED,
    LOST,
    REJECTED,
    GoldenRun,
    at,
    event,
    move,
    provider_info,
    read,
    record,
    write_measured_move,
)


@pytest.mark.parametrize(
    ("operation_id", "outcome", "evidence", "error", "seconds", "duration_s"),
    [
        (COMPLETED, OperationState.COMPLETED, ValueKind.SIMULATED, None, 0.125, 1.0),
        (CANCELLED, OperationState.CANCELLED, ValueKind.SIMULATED, None, 1.125, 0.5),
        (REJECTED, OperationState.REJECTED, None, ErrorCode.OUT_OF_RANGE, 1.625, 0.0),
        (EXPIRED, OperationState.EXPIRED, None, ErrorCode.EXPIRED, 1.75, 0.0),
        (FAILED, OperationState.FAILED, ValueKind.SIMULATED, ErrorCode.STALLED, 1.75, 2.0),
        (LOST, OperationState.OUTCOME_UNKNOWN, None, ErrorCode.PROVIDER_UNAVAILABLE, 3.75, 0.25),
    ],
    ids=["completed", "cancelled", "rejected", "expired", "failed", "outcome unknown"],
)
def test_each_operation_becomes_an_episode_with_its_outcome(
    golden: Recording,
    operation_id: UUID,
    outcome: OperationState,
    evidence: ValueKind | None,
    error: ErrorCode | None,
    seconds: float,
    duration_s: float,
) -> None:
    episode = next(e for e in golden.episodes() if e.episode_id == operation_id)

    assert episode.outcome is outcome
    assert episode.outcome_recorded is True
    assert episode.evidence is evidence
    assert episode.error is error
    assert episode.t_start == at(seconds)
    assert episode.duration_s == duration_s


def test_there_is_one_episode_per_operation_in_the_order_requested(golden: Recording) -> None:
    assert [e.episode_id for e in golden.episodes()] == [
        COMPLETED,
        CANCELLED,
        REJECTED,
        EXPIRED,
        FAILED,
        LOST,
    ]


def test_an_episode_carries_what_the_request_and_the_recording_know(golden: Recording) -> None:
    episode = golden.episodes()[1]

    assert episode.robot_id == "test-robot"
    assert episode.target is Target.FAKE
    assert episode.capability == "joint.move"
    assert episode.task == "nod down"
    assert episode.principal == "operator:test"
    assert episode.message == "motion stopped on request"
    assert episode.trace_id is None
    assert episode.revisions == Revisions(
        provider="fake@0.1.0", contracts="0.1.0", recorder="hewnity-data@0.1.0"
    )


def test_an_expired_request_starts_when_it_was_refused_not_when_it_was_issued(
    golden: Recording,
) -> None:
    request = next(r for r in golden.requests if r.operation_id == EXPIRED)
    episode = next(e for e in golden.episodes() if e.episode_id == EXPIRED)

    assert request.issued_at == at(-0.25)  # the issuer's clock, two seconds stale
    assert episode.t_start == at(1.75)  # the provider's clock


def test_an_operation_with_no_terminal_event_has_an_unknown_outcome() -> None:
    def write(recorder: Recorder) -> None:
        recorder.write_request(move(COMPLETED, {"head.rothead": 0.5}))
        recorder.write_event(event(COMPLETED, OperationState.ACCEPTED, seconds=0.5))
        recorder.write_event(event(COMPLETED, OperationState.RUNNING, seconds=0.75))
        recorder.write_event(event(COMPLETED, OperationState.RUNNING, seconds=1.25))

    (episode,) = read(record(write)).episodes()

    assert episode.outcome is OperationState.OUTCOME_UNKNOWN
    assert episode.outcome_recorded is False
    assert episode.evidence is None
    assert episode.error is None
    assert episode.t_start == at(0.5)
    assert episode.duration_s == 0.75  # as far as the recording goes


def test_a_request_with_no_events_is_still_an_episode() -> None:
    (episode,) = read(
        record(lambda r: r.write_request(move(COMPLETED, {"head.rothead": 0.5}, seconds=2.0)))
    ).episodes()

    assert episode.outcome is OperationState.OUTCOME_UNKNOWN
    assert episode.outcome_recorded is False
    assert episode.t_start == at(2.0)  # only the request's own time is known
    assert episode.duration_s == 0.0


def test_a_resubmitted_operation_never_makes_a_second_episode() -> None:
    first = move(COMPLETED, {"head.rothead": 0.5}, task="the first submission")
    again = move(COMPLETED, {"head.rothead": -0.5}, seconds=1.0, task="the same ID again")

    def write(recorder: Recorder) -> None:
        recorder.write_request(first)
        recorder.write_event(event(COMPLETED, OperationState.ACCEPTED))
        recorder.write_request(again)

    recording = read(record(write))

    assert recording.requests == (first, again)  # both submissions are on record
    (episode,) = recording.episodes()
    assert episode.task == "the first submission"


def test_nothing_after_the_terminal_event_changes_the_outcome() -> None:
    def write(recorder: Recorder) -> None:
        recorder.write_request(move(COMPLETED, {"head.rothead": 0.5}))
        recorder.write_event(event(COMPLETED, OperationState.ACCEPTED))
        recorder.write_event(event(COMPLETED, OperationState.RUNNING, seconds=0.5))
        recorder.write_event(event(COMPLETED, OperationState.CANCELLED, seconds=1.0))
        recorder.write_event(
            event(COMPLETED, OperationState.COMPLETED, seconds=3.0, evidence=ValueKind.SIMULATED)
        )

    (episode,) = read(record(write)).episodes()

    assert episode.outcome is OperationState.CANCELLED
    assert episode.duration_s == 1.0


def test_events_without_a_request_are_reported_and_make_no_episode() -> None:
    def write(recorder: Recorder) -> None:
        recorder.write_request(move(COMPLETED, {"head.rothead": 0.5}))
        recorder.write_event(event(CANCELLED, OperationState.ACCEPTED))

    recording = read(record(write))

    assert [e.episode_id for e in recording.episodes()] == [COMPLETED]
    assert len(recording.events) == 1  # the event itself is still returned
    assert recording.damage == (
        "1 operation(s) have events but no request in the recording, so they have no episode",
    )


def test_an_outcome_whose_claimed_evidence_was_refused_is_unknown() -> None:
    (episode,) = read(record(write_measured_move)).episodes()  # on the fake target

    assert episode.outcome is OperationState.OUTCOME_UNKNOWN  # nothing honest establishes it
    assert episode.outcome_recorded is False
    assert episode.evidence is None


def test_a_hardware_episode_keeps_its_measured_evidence() -> None:
    (episode,) = read(record(write_measured_move, provider_info(Target.HARDWARE))).episodes()

    assert episode.target is Target.HARDWARE
    assert episode.outcome is OperationState.COMPLETED
    assert episode.evidence is ValueKind.MEASURED


def test_no_golden_episode_claims_measured_evidence(golden: Recording) -> None:
    assert {episode.evidence for episode in golden.episodes()} == {ValueKind.SIMULATED, None}


def test_a_file_cut_during_an_operation_reports_that_operation_as_unknown(
    golden_run: GoldenRun,
) -> None:
    summary = make_reader(io.BytesIO(golden_run.data)).get_summary()
    assert summary is not None
    # Cut where the chunk that holds the cancel request begins: the second operation is running.
    cancel_asked = to_ns(at(1.5))
    cut = next(c for c in summary.chunk_indexes if c.message_end_time >= cancel_asked)

    recording = read(golden_run.data[: cut.chunk_start_offset])

    episodes = recording.episodes()
    assert recording.damaged
    assert recording.events[-1].state is OperationState.RUNNING
    assert [e.outcome for e in episodes] == [
        OperationState.COMPLETED,
        OperationState.OUTCOME_UNKNOWN,
    ]
    assert [e.outcome_recorded for e in episodes] == [True, False]


def test_a_recording_that_cannot_be_decoded_has_no_episodes() -> None:
    assert read(b"").episodes() == ()
