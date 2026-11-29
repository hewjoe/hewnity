"""The layout of a recording, checked with the MCAP library's own reader, not with ours."""

import io
import json
from pathlib import Path

import pytest
from hewnity_contracts import CONTRACT_VERSION, lookup
from hewnity_contracts.export import render
from hewnity_data import Recorder, read_recording
from hewnity_data.layout import to_ns
from mcap.reader import make_reader
from mcap.summary import Summary

from .support import COMPLETED, GoldenRun, move, observation, provider_info, record, record_golden

PUBLISHED = {
    "hewnity.OperationRequest": "operation-request.schema.json",
    "hewnity.OperationEvent": "operation-event.schema.json",
    "hewnity.Observation": "observation.schema.json",
}


def summary_of(data: bytes) -> Summary:
    summary = make_reader(io.BytesIO(data)).get_summary()
    assert summary is not None
    return summary


def test_the_file_says_which_robot_target_and_contract_version_it_holds(
    golden_run: GoldenRun,
) -> None:
    records = {r.name: r.metadata for r in make_reader(io.BytesIO(golden_run.data)).iter_metadata()}

    assert records["hewnity.recording"] == {
        "format": "hewnity.recording/v0",
        "robot_id": "test-robot",
        "target": "fake",
        "contract_version": CONTRACT_VERSION,
        "provider_id": "fake",
        "provider_version": "0.1.0",
        "recorder_version": "0.1.0",
        "media_allowed": "false",
    }


def test_every_channel_carries_the_json_schema_of_its_contract_type(golden_run: GoldenRun) -> None:
    summary = summary_of(golden_run.data)
    published = render()

    assert {schema.name for schema in summary.schemas.values()} == set(PUBLISHED)
    for channel in summary.channels.values():
        schema = summary.schemas[channel.schema_id]
        assert channel.message_encoding == "json"
        assert schema.encoding == "jsonschema"
        assert json.loads(schema.data) == json.loads(published[PUBLISHED[schema.name]])


def test_requests_and_events_have_a_channel_each_in_the_operations_tier(
    golden_run: GoldenRun,
) -> None:
    summary = summary_of(golden_run.data)
    schemas = {c.topic: summary.schemas[c.schema_id].name for c in summary.channels.values()}

    assert schemas["/hewnity/operations/request"] == "hewnity.OperationRequest"
    assert schemas["/hewnity/operations/event"] == "hewnity.OperationEvent"


def test_an_observation_channel_names_its_catalog_metric_and_joint(golden_run: GoldenRun) -> None:
    summary = summary_of(golden_run.data)
    observed = {
        channel.topic: channel.metadata
        for channel in summary.channels.values()
        if summary.schemas[channel.schema_id].name == "hewnity.Observation"
    }

    assert observed["/hewnity/telemetry/joint.position.observed/head.rothead"] == {
        "metric": "joint.position.observed",
        "unit": "rad",
        "tier": "telemetry",
        "privacy": "none",
        "joint": "head.rothead",
    }
    assert len(observed) == 3  # one per joint of the fake provider
    assert all(lookup(metadata["metric"]) for metadata in observed.values())


def test_a_message_is_logged_at_the_time_its_value_carries(golden_run: GoldenRun) -> None:
    reader = make_reader(io.BytesIO(golden_run.data))

    logged = [
        message.log_time
        for _, _, message in reader.iter_messages(
            "/hewnity/operations/request", log_time_order=False
        )
    ]

    assert logged == [to_ns(request.issued_at) for request in golden_run.requests]
    assert logged[0] == 1_767_225_600_125_000_000  # 2026-01-01T00:00:00.125Z


def test_the_same_run_gives_the_same_bytes(golden_run: GoldenRun) -> None:
    assert record_golden().data == golden_run.data


def test_a_recorder_given_a_path_opens_and_closes_the_file(tmp_path: Path) -> None:
    path = tmp_path / "run.mcap"

    with Recorder(path, provider_info()) as recorder:
        recorder.write_observation(observation())

    recording = read_recording(path)
    assert not recording.damaged
    assert len(recording.samples) == 1


def test_closing_twice_is_harmless_and_writing_after_close_is_an_error() -> None:
    stream = io.BytesIO()
    recorder = Recorder(stream, provider_info())
    recorder.close()
    size = len(stream.getvalue())

    recorder.close()

    assert len(stream.getvalue()) == size
    with pytest.raises(ValueError, match="closed"):
        recorder.write_request(move(COMPLETED, {"head.rothead": 0.1}))
    with pytest.raises(ValueError, match="closed"):
        recorder.write_observation(observation())


def test_an_empty_recording_still_explains_itself() -> None:
    data = record(lambda recorder: None)

    summary = summary_of(data)

    assert {c.topic for c in summary.channels.values()} == {
        "/hewnity/operations/request",
        "/hewnity/operations/event",
    }
    assert len(summary.schemas) == 3
