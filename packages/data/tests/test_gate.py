"""The catalog and privacy rules: what the recorder refuses, and that it counts it."""

import io

import pytest
from hewnity_contracts import (
    CATALOG,
    Cadence,
    MetricSpec,
    OperationState,
    PrivacyClass,
    Tier,
    Unit,
)
from hewnity_data import Recorder, Recording, Refusal, RefusalReason

from .support import COMPLETED, event, move, observation, provider_info, read, record

# A stand-in for a media metric. The catalog has none yet. The number is synthetic.
MEDIA = MetricSpec(
    name="audio.level",
    description="Synthetic stand-in for a media-tier metric.",
    unit=Unit.RATIO,
    source="provider",
    cadence=Cadence.FRAME,
    tier=Tier.MEDIA,
    privacy=PrivacyClass.PERSONAL,
    labels=("robot_id",),
)
PERSONAL = MEDIA.model_copy(update={"name": "presence.distance", "tier": Tier.TELEMETRY})


@pytest.mark.parametrize(
    ("name", "unit", "metric", "joint"),
    [
        ("head.rothead.position", Unit.RADIAN, "joint.position.observed", "head.rothead"),
        (
            "head.rothead.velocity",
            Unit.RADIAN_PER_SECOND,
            "joint.velocity.observed",
            "head.rothead",
        ),
        ("leftArm.bicep.current", Unit.AMPERE, "joint.current", "leftArm.bicep"),
        ("leftArm.bicep.temperature", Unit.DEGREE_CELSIUS, "joint.temperature", "leftArm.bicep"),
        ("control.loop.duration", Unit.SECOND, "control.loop.duration", None),
    ],
)
def test_an_observation_name_maps_to_a_catalog_metric(
    name: str, unit: Unit, metric: str, joint: str | None
) -> None:
    recording = read(record(lambda r: r.write_observation(observation(name, 1.0, unit=unit))))

    (sample,) = recording.samples
    assert (sample.metric, sample.joint) == (metric, joint)
    assert sample.observation.name == name  # the value itself is written unchanged
    assert recording.refusals == ()


def test_an_uncatalogued_metric_is_refused_and_counted() -> None:
    stream = io.BytesIO()
    recorder = Recorder(stream, provider_info())
    recorder.write_observation(observation("head.rothead.position"))
    recorder.write_observation(observation("head.rothead.torque", 0.2))
    recorder.write_observation(observation("head.rothead.torque", 0.3, seconds=0.1))
    recorder.write_observation(observation("battery.level", 0.9, unit=Unit.RATIO))
    counted = recorder.refusals
    recorder.close()

    recording = read(stream.getvalue())

    assert counted == (
        Refusal(reason=RefusalReason.UNCATALOGUED, name="battery.level", count=1),
        Refusal(reason=RefusalReason.UNCATALOGUED, name="head.rothead.torque", count=2),
    )
    assert recording.refusals == counted  # the counts are in the file too
    assert [s.observation.name for s in recording.samples] == ["head.rothead.position"]


@pytest.mark.parametrize(
    "name",
    [
        "joint.position.observed",  # which joint?
        "power.rail.voltage",  # which power domain?
        "host.cpu.utilization",  # which host?
        "rothead.position",  # a joint is `assembly.joint`
        "head.rothead.neck.position",
    ],
)
def test_a_name_that_cannot_be_given_its_labels_is_refused(name: str) -> None:
    recording = read(record(lambda r: r.write_observation(observation(name, unit=Unit.VOLT))))

    assert recording.samples == ()
    assert recording.refusals == (Refusal(reason=RefusalReason.UNCATALOGUED, name=name, count=1),)


def test_a_value_in_the_wrong_unit_is_refused_and_counted() -> None:
    recording = read(
        record(lambda r: r.write_observation(observation("head.rothead.position", unit=Unit.METRE)))
    )

    assert recording.samples == ()
    assert recording.refusals == (
        Refusal(reason=RefusalReason.UNIT_MISMATCH, name="head.rothead.position", count=1),
    )


@pytest.mark.parametrize("metric", [MEDIA, PERSONAL], ids=["media tier", "personal data"])
def test_media_and_personal_data_are_refused_unless_allowed(metric: MetricSpec) -> None:
    value = observation(metric.name, 0.4, unit=Unit.RATIO)

    def recorded(*, allow_media: bool) -> Recording:
        stream = io.BytesIO()
        with Recorder(
            stream, provider_info(), catalog=(*CATALOG, metric), allow_media=allow_media
        ) as recorder:
            recorder.write_observation(value)
        return read(stream.getvalue())

    off, on = recorded(allow_media=False), recorded(allow_media=True)

    assert off.samples == ()
    assert off.refusals == (
        Refusal(reason=RefusalReason.MEDIA_NOT_ALLOWED, name=metric.name, count=1),
    )
    assert off.info is not None and off.info.media_allowed is False
    assert [s.observation for s in on.samples] == [value]
    assert on.refusals == ()
    assert on.info is not None and on.info.media_allowed is True


def test_an_event_is_kept_when_an_observation_inside_it_is_refused() -> None:
    kept = observation("head.rothead.position", 0.1)
    reported = event(
        COMPLETED,
        OperationState.RUNNING,
        observations=(kept, observation("head.rothead.torque", 0.2)),
    )

    def write(recorder: Recorder) -> None:
        recorder.write_request(move(COMPLETED, {"head.rothead": 0.1}))
        recorder.write_event(reported)

    recording = read(record(write))

    (recorded,) = recording.events
    assert recorded.observations == (kept,)
    assert recorded == reported.model_copy(update={"observations": (kept,)})
    assert recording.refusals == (
        Refusal(reason=RefusalReason.UNCATALOGUED, name="head.rothead.torque", count=1),
    )
