"""Frames: commanded and observed positions side by side at a fixed rate."""

import math
from uuid import UUID

import pytest
from hewnity_contracts import OperationState, Target, Unit, ValueKind
from hewnity_data import Frame, Recorder, Recording, RecordingInfo, Sample

from .support import (
    CANCELLED,
    COMPLETED,
    FAILED,
    LOST,
    REJECTED,
    TICK,
    event,
    move,
    observation,
    provider_info,
    read,
    record,
    write_measured_move,
)

TICK_RATE = 1 / TICK  # 8 Hz: one frame per tick of the golden run
JOINTS = ("head.neck", "head.rothead", "leftArm.bicep")
NECK, ROTHEAD, BICEP = 0, 1, 2
COMMANDED, UNKNOWN, SIMULATED = ValueKind.COMMANDED, ValueKind.UNKNOWN, ValueKind.SIMULATED


def age_of(frame: Frame, joint: int) -> float:
    age = frame.observed_age_s[joint]
    assert age is not None
    return age


def test_the_golden_episode_has_one_frame_per_tick_with_both_sides(golden: Recording) -> None:
    table = golden.frames(COMPLETED, rate_hz=TICK_RATE)

    assert table.episode_id == COMPLETED
    assert table.rate_hz == 8.0
    assert table.unit is Unit.RADIAN
    assert table.joints == JOINTS
    assert [frame.index for frame in table.frames] == list(range(9))
    assert [frame.t_s for frame in table.frames] == [i * TICK for i in range(9)]
    # The fake moves 0.0625 rad per tick, and every value is exact in binary.
    assert [frame.observed[ROTHEAD] for frame in table.frames] == [i * 0.0625 for i in range(9)]
    assert [frame.commanded[ROTHEAD] for frame in table.frames] == [None] + [0.5] * 8
    assert [frame.commanded_kind[ROTHEAD] for frame in table.frames] == [UNKNOWN] + [COMMANDED] * 8
    assert all(frame.observed_kind == (SIMULATED,) * 3 for frame in table.frames)
    assert all(frame.observed_age_s == (0.0, 0.0, 0.0) for frame in table.frames)


def test_the_last_frame_of_a_completed_move_shows_the_joint_at_its_target(
    golden: Recording,
) -> None:
    last = golden.frames(COMPLETED, rate_hz=TICK_RATE).frames[-1]

    assert last.t_s == 1.0
    assert last.commanded[ROTHEAD] == last.observed[ROTHEAD] == 0.5


def test_a_joint_the_request_does_not_name_has_no_commanded_value(golden: Recording) -> None:
    table = golden.frames(COMPLETED, rate_hz=TICK_RATE)

    for frame in table.frames:
        assert (frame.commanded[NECK], frame.commanded[BICEP]) == (None, None)
        assert (frame.commanded_kind[NECK], frame.commanded_kind[BICEP]) == (UNKNOWN, UNKNOWN)
        assert (frame.observed[NECK], frame.observed[BICEP]) == (0.0, 0.0)


@pytest.mark.parametrize(("rate_hz", "count"), [(4.0, 5), (8.0, 9), (16.0, 17), (30.0, 31)])
def test_the_rate_is_a_parameter(golden: Recording, rate_hz: float, count: int) -> None:
    table = golden.frames(COMPLETED, rate_hz=rate_hz)

    assert table.rate_hz == rate_hz
    assert len(table.frames) == count
    assert [frame.t_s for frame in table.frames] == [i / rate_hz for i in range(count)]


def test_a_slower_rate_takes_every_other_tick(golden: Recording) -> None:
    table = golden.frames(COMPLETED, rate_hz=4.0)

    assert [frame.observed[ROTHEAD] for frame in table.frames] == [0.0, 0.125, 0.25, 0.375, 0.5]


def test_a_faster_rate_holds_the_last_report_and_says_how_old_it_is(golden: Recording) -> None:
    table = golden.frames(COMPLETED, rate_hz=16.0)

    assert [frame.observed[ROTHEAD] for frame in table.frames[:5]] == [
        0.0,
        0.0,  # held: nothing newer was reported, and nothing is interpolated
        0.0625,
        0.0625,
        0.125,
    ]
    assert [frame.observed_age_s[ROTHEAD] for frame in table.frames[:5]] == [
        0.0,
        0.0625,
        0.0,
        0.0625,
        0.0,
    ]


def test_a_frame_never_shows_a_report_from_after_its_time(golden: Recording) -> None:
    table = golden.frames(COMPLETED, rate_hz=30.0)

    for frame in table.frames:
        assert 0.0 <= age_of(frame, ROTHEAD) < TICK
        ticks_so_far = math.floor(frame.t_s / TICK + 1e-9)
        assert frame.observed[ROTHEAD] == ticks_so_far * 0.0625
    fourth = table.frames[4]  # at 0.1333 s, just after the tick at 0.125 s
    assert fourth.observed[ROTHEAD] == 0.0625
    assert math.isclose(age_of(fourth, ROTHEAD), 4 / 30 - TICK, abs_tol=1e-9)


def test_a_cancelled_move_is_commanded_only_while_it_runs(golden: Recording) -> None:
    table = golden.frames(CANCELLED, rate_hz=TICK_RATE)

    # accepted, running x3 (the cancel is asked for at the third), then stopped
    assert [frame.commanded[NECK] for frame in table.frames] == [None, -1.0, -1.0, -1.0, None]
    assert [frame.observed[NECK] for frame in table.frames] == [
        0.0,
        -0.0625,
        -0.125,
        -0.1875,
        -0.1875,
    ]


def test_a_stalled_joint_shows_the_command_and_the_observation_apart(golden: Recording) -> None:
    table = golden.frames(FAILED, rate_hz=TICK_RATE)

    assert len(table.frames) == 17  # two seconds
    assert all(frame.commanded[ROTHEAD] == 0.0 for frame in table.frames[1:])
    assert all(frame.observed[ROTHEAD] == 0.5 for frame in table.frames)


def test_a_rejected_request_has_one_frame_and_commands_nothing(golden: Recording) -> None:
    (frame,) = golden.frames(REJECTED, rate_hz=TICK_RATE).frames

    assert frame.commanded == (None, None, None)
    assert frame.commanded_kind == (UNKNOWN, UNKNOWN, UNKNOWN)
    assert frame.observed == (-0.1875, 0.5, 0.0)  # where the earlier operations left the joints


def test_a_lost_connection_ends_the_frames_at_the_last_event(golden: Recording) -> None:
    table = golden.frames(LOST, rate_hz=TICK_RATE)

    assert [frame.commanded[NECK] for frame in table.frames] == [None, 0.5, 0.5]
    assert [frame.observed[NECK] for frame in table.frames] == [-0.1875, -0.125, -0.0625]


def test_a_joint_is_unknown_until_it_is_first_reported_and_after_a_lost_reading() -> None:
    def write(recorder: Recorder) -> None:
        recorder.write_request(move(COMPLETED, {"head.rothead": 0.5}))
        recorder.write_event(event(COMPLETED, OperationState.ACCEPTED))
        recorder.write_event(event(COMPLETED, OperationState.RUNNING, seconds=0.5))
        recorder.write_observation(observation("head.rothead.position", 0.25, seconds=1.0))
        recorder.write_observation(observation("head.rothead.position", None, seconds=2.0))
        recorder.write_event(event(COMPLETED, OperationState.OUTCOME_UNKNOWN, seconds=2.0))

    table = read(record(write)).frames(COMPLETED, rate_hz=2.0)

    assert [frame.observed[0] for frame in table.frames] == [None, None, 0.25, 0.25, None]
    assert [frame.observed_kind[0] for frame in table.frames] == [
        UNKNOWN,
        UNKNOWN,
        SIMULATED,
        SIMULATED,
        UNKNOWN,
    ]
    assert [frame.observed_age_s[0] for frame in table.frames] == [None, None, 0.0, 0.5, 0.0]


def test_reports_at_the_same_instant_resolve_to_the_one_written_last() -> None:
    def write(recorder: Recorder) -> None:
        recorder.write_request(move(COMPLETED, {"head.rothead": 0.5}))
        recorder.write_observation(observation("head.rothead.position", 0.1))
        recorder.write_observation(observation("head.rothead.position", 0.2))
        recorder.write_event(event(COMPLETED, OperationState.ACCEPTED))

    (frame,) = read(record(write)).frames(COMPLETED, rate_hz=10.0).frames

    assert frame.observed == (0.2,)


def test_each_joint_keeps_the_kind_it_was_reported_with() -> None:
    recording = read(record(write_measured_move, provider_info(Target.HARDWARE)))

    (frame,) = recording.frames(COMPLETED, rate_hz=10.0).frames

    assert recording.frames(COMPLETED, rate_hz=10.0).joints == ("head.neck", "head.rothead")
    assert frame.observed == (0.1, 0.25)
    assert frame.observed_kind == (ValueKind.ESTIMATED, ValueKind.MEASURED)


def test_no_golden_frame_shows_a_measured_value(golden: Recording) -> None:
    kinds = {
        kind
        for episode in golden.episodes()
        for frame in golden.frames(episode.episode_id, rate_hz=TICK_RATE).frames
        for kind in frame.observed_kind
    }

    assert kinds == {SIMULATED}


def test_only_positions_in_radians_enter_the_table() -> None:
    request = move(COMPLETED, {"head.rothead": 0.5})
    recording = Recording(
        info=RecordingInfo(
            format="hewnity.recording/v0",
            robot_id="test-robot",
            target=Target.FAKE,
            contract_version="0.1.0",
            provider_id="synthetic",
            provider_version="0.0.0",
            recorder_version="0.0.0",
            media_allowed=False,
        ),
        requests=(request,),
        events=(event(COMPLETED, OperationState.ACCEPTED),),
        samples=(
            Sample(
                metric="joint.position.observed",
                joint="head.rothead",
                observation=observation("head.rothead.position", 0.3, unit=Unit.METRE),
            ),
            Sample(
                metric="joint.velocity.observed",
                joint="head.rothead",
                observation=observation("head.rothead.velocity", 0.7, unit=Unit.RADIAN_PER_SECOND),
            ),
        ),
        refusals=(),
        damage=(),
    )

    (frame,) = recording.frames(COMPLETED, rate_hz=10.0).frames

    assert frame.observed == (None,)
    assert frame.observed_kind == (UNKNOWN,)


@pytest.mark.parametrize("rate_hz", [0.0, -30.0, math.inf, math.nan])
def test_a_rate_that_is_not_a_positive_number_is_refused(golden: Recording, rate_hz: float) -> None:
    with pytest.raises(ValueError, match="rate_hz"):
        golden.frames(COMPLETED, rate_hz=rate_hz)


def test_frames_for_an_operation_that_is_not_in_the_recording_are_an_error(
    golden: Recording,
) -> None:
    with pytest.raises(KeyError, match="no episode"):
        golden.frames(UUID(int=99), rate_hz=TICK_RATE)
