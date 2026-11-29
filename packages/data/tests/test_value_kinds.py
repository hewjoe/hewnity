"""Ground rule 4: a simulated value never looks like a hardware measurement."""

import pytest
from hewnity_contracts import OperationState, Target, ValueKind
from hewnity_data import Recording, Refusal, RefusalReason

from .support import (
    ESTIMATED,
    MEASURED,
    foreign_recording,
    observation,
    provider_info,
    read,
    record,
    write_measured_move,
)

VIRTUAL = [Target.FAKE, Target.MOCK, Target.SIM, Target.REPLAY]
REFUSED = RefusalReason.MEASURED_ON_VIRTUAL_TARGET


def test_no_value_in_the_golden_recording_reads_back_as_measured(golden: Recording) -> None:
    recorded = [sample.observation for sample in golden.samples]
    inside_events = [o for e in golden.events for o in e.observations]

    assert {o.kind for o in recorded} == {ValueKind.SIMULATED, ValueKind.UNKNOWN}
    assert {o.kind for o in inside_events} == {ValueKind.SIMULATED}
    assert {e.evidence for e in golden.events} == {ValueKind.SIMULATED, None}


@pytest.mark.parametrize("target", VIRTUAL)
def test_a_virtual_target_never_writes_a_measurement(target: Target) -> None:
    recording = read(record(lambda r: r.write_observation(MEASURED), provider_info(target)))

    assert recording.samples == ()
    assert recording.refusals == (Refusal(reason=REFUSED, name="head.rothead.position", count=1),)


def test_an_event_on_a_virtual_target_cannot_claim_a_measurement() -> None:
    recording = read(record(write_measured_move))

    # The completed event claimed measured evidence, so it is refused whole. The running
    # event is kept without the measured value it carried.
    assert [e.state for e in recording.events] == [OperationState.ACCEPTED, OperationState.RUNNING]
    assert recording.events[1].observations == ()
    assert [s.observation for s in recording.samples] == [ESTIMATED]
    assert recording.refusals == (
        Refusal(reason=REFUSED, name="head.rothead.position", count=2),
        Refusal(reason=REFUSED, name="operation.event.evidence", count=1),
    )


def test_a_hardware_recording_keeps_measured_values_as_measured() -> None:
    recording = read(record(write_measured_move, provider_info(Target.HARDWARE)))

    assert [s.observation for s in recording.samples] == [MEASURED, ESTIMATED]
    assert recording.events[1].observations == (MEASURED,)
    assert recording.events[2].evidence is ValueKind.MEASURED
    assert recording.refusals == ()
    assert not recording.damaged


def test_a_measurement_in_a_virtual_targets_file_is_withheld_when_read() -> None:
    """A file from some other writer, or an edited one, gets the same rule on the way in."""
    simulated = observation("head.rothead.position", 0.25, seconds=1.0)
    data = foreign_recording("fake", [MEASURED.model_dump_json(), simulated.model_dump_json()])

    recording = read(data)

    assert [s.observation for s in recording.samples] == [simulated]
    assert recording.damage == (
        "1 value(s) labelled 'measured' were withheld: the recording's target has no hardware",
    )


def test_the_same_file_from_hardware_is_read_as_it_is() -> None:
    recording = read(foreign_recording("hardware", [MEASURED.model_dump_json()]))

    assert [s.observation for s in recording.samples] == [MEASURED]
    assert not recording.damaged
