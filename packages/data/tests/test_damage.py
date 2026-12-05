"""A damaged recording is reported as damaged, and what can be read is still returned."""

import io

from hewnity_contracts import OperationState
from hewnity_data import Recorder, Recording
from mcap.reader import make_reader

from .support import (
    COMPLETED,
    GoldenRun,
    event,
    foreign_recording,
    move,
    observation,
    read,
    record,
)

CUT_SHORT = "it was cut short, never closed, or corrupted"


def test_a_truncated_file_is_damaged_and_keeps_what_was_read(
    golden_run: GoldenRun, golden: Recording
) -> None:
    data = golden_run.data
    kept: list[int] = []

    for length in range(0, len(data), 61):
        recording = read(data[:length])  # never raises

        assert recording.damaged
        assert any(CUT_SHORT in note for note in recording.damage)
        # What comes back is a prefix of what was written: nothing invented, nothing reordered.
        assert recording.requests == golden.requests[: len(recording.requests)]
        assert recording.events == golden.events[: len(recording.events)]
        assert recording.samples == golden.samples[: len(recording.samples)]
        kept.append(len(recording.requests) + len(recording.events) + len(recording.samples))

    assert kept == sorted(kept)  # a longer file never yields less
    assert kept[0] == 0
    assert kept[-1] > 100  # most of the 150 messages survive a cut near the end


def test_a_recording_that_was_never_closed_keeps_its_operation_records() -> None:
    """A crash loses only what was buffered: operation state changes are already in the file."""
    request = move(COMPLETED, {"head.rothead": 0.5})
    accepted = event(COMPLETED, OperationState.ACCEPTED)
    running = event(COMPLETED, OperationState.RUNNING, seconds=0.125)

    def write(recorder: Recorder) -> None:
        recorder.write_observation(observation("head.rothead.position", 0.0))
        recorder.write_request(request)
        recorder.write_event(accepted)
        recorder.write_event(running)
        recorder.write_event(event(COMPLETED, OperationState.RUNNING, seconds=0.25))  # buffered
        recorder.write_observation(observation("head.rothead.position", 0.1, seconds=0.25))

    recording = read(record(write, close=False))

    assert recording.damaged
    assert recording.requests == (request,)
    assert recording.events == (accepted, running)
    assert len(recording.samples) == 1
    assert recording.refusals is None  # the closing record was never written


def test_an_empty_file_and_a_file_that_is_not_mcap_are_damaged_not_errors() -> None:
    for data in (b"", b"this is not a recording\n" * 4):
        recording = read(data)

        assert recording.damaged
        assert recording.info is None
        assert recording.requests == recording.events == recording.samples == ()


def test_a_corrupted_chunk_is_reported_and_what_precedes_it_is_returned(
    golden_run: GoldenRun, golden: Recording
) -> None:
    summary = make_reader(io.BytesIO(golden_run.data)).get_summary()
    assert summary is not None
    third = summary.chunk_indexes[2]
    corrupted = bytearray(golden_run.data)
    corrupted[third.chunk_start_offset + third.chunk_length - 1] ^= 0xFF  # inside its payload

    recording = read(bytes(corrupted))

    assert recording.damaged
    assert any(CUT_SHORT in note for note in recording.damage)
    assert recording.info == golden.info
    assert 0 < len(recording.events) < len(golden.events)
    assert recording.events == golden.events[: len(recording.events)]


def test_an_edit_to_the_recording_metadata_is_detected(golden_run: GoldenRun) -> None:
    """The metadata sits outside the chunks. The data-section checksum still covers it."""
    edited = golden_run.data.replace(b"\x04\x00\x00\x00fake", b"\x04\x00\x00\x00mock", 1)
    assert edited != golden_run.data

    recording = read(edited)

    assert recording.info is not None and recording.info.target == "mock"  # as the file says
    assert len(recording.events) == 42  # and everything is still returned
    assert any("CRCValidationError" in note for note in recording.damage)


def test_a_file_with_no_recording_metadata_is_not_decoded() -> None:
    """Without the metadata the target is unknown, and so is what a value kind may claim."""
    data = record(lambda recorder: recorder.write_observation(observation()))
    renamed = data.replace(b"hewnity.recording", b"another.recording")
    assert renamed != data

    recording = read(renamed)

    assert recording.info is None
    assert recording.samples == ()
    assert any("nothing was decoded" in note for note in recording.damage)
    assert any("1 message(s) came before" in note for note in recording.damage)


def test_a_message_that_does_not_fit_the_contract_is_counted_not_fatal() -> None:
    """A later contract version may add a field. This reader says so and reads the rest."""
    fits = observation("head.rothead.position", 0.25)
    newer = fits.model_dump_json().replace("{", '{"confidence":0.9,', 1)

    recording = read(foreign_recording("fake", [newer, fits.model_dump_json(), newer]))

    assert [s.observation for s in recording.samples] == [fits]
    assert recording.damage == (
        "2 message(s) on /hewnity/telemetry/joint.position.observed/head.rothead "
        "do not fit the contract type their channel names",
    )


def test_recording_metadata_in_an_unknown_format_is_reported() -> None:
    data = record(lambda recorder: recorder.write_observation(observation()))
    later = data.replace(b"hewnity.recording/v0", b"hewnity.recording/v9")
    assert later != data

    recording = read(later)

    assert recording.info is None
    assert recording.samples == ()
    assert recording.damage[0] == (
        "the 'hewnity.recording' metadata is not in the form this reader knows"
    )
