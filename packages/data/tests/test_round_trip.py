"""What goes into a recording comes back out, value for value."""

from hewnity_contracts import ValueKind
from hewnity_data import Recording

from .support import GoldenRun


def test_a_recording_round_trips_without_loss(golden_run: GoldenRun, golden: Recording) -> None:
    assert golden.requests == golden_run.requests
    assert golden.events == golden_run.events
    assert tuple(sample.observation for sample in golden.samples) == golden_run.observations
    assert len(golden.requests) == 6
    assert len(golden.events) == 42
    assert len(golden.samples) == 102


def test_an_intact_recording_reports_no_damage_and_no_refusals(golden: Recording) -> None:
    assert not golden.damaged
    assert golden.damage == ()
    assert golden.refusals == ()


def test_the_recording_describes_itself_to_the_reader(golden: Recording) -> None:
    assert golden.info is not None
    assert golden.info.robot_id == "test-robot"
    assert golden.info.target == "fake"
    assert golden.info.contract_version == "0.1.0"
    assert golden.info.provider_id == "fake"
    assert golden.info.media_allowed is False


def test_a_value_with_no_reading_comes_back_as_unknown(golden: Recording) -> None:
    lost = [s.observation for s in golden.samples if s.observation.value is None]

    assert len(lost) == 3  # one per joint, reported after the connection was lost
    assert all(observation.kind is ValueKind.UNKNOWN for observation in lost)


def test_every_sample_names_its_catalog_metric_and_joint(golden: Recording) -> None:
    assert {sample.metric for sample in golden.samples} == {"joint.position.observed"}
    assert {sample.joint for sample in golden.samples} == {
        "head.rothead",
        "head.neck",
        "leftArm.bicep",
    }
    assert all(s.observation.name == f"{s.joint}.position" for s in golden.samples)
