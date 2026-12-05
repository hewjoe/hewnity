"""The golden recording: a scripted run of the fake provider, regenerated on every test run.

`*.mcap` is ignored in this repository so that no recording is ever committed. The golden
file is therefore made in memory from the script in `support.py`, and what is committed is
`golden.summary.jsonl`: one JSON record per line for the recording, its channels, its
episodes, and the frames of the golden episode. A change to the recording shows up as a
readable diff of that file.
"""

import io
import json
from pathlib import Path
from typing import Any

import pytest
from hewnity_contracts import OperationState, ValueKind
from hewnity_data import Recording
from mcap.reader import make_reader

from .support import COMPLETED, TICK, GoldenRun, at, read

SUMMARY = Path(__file__).with_name("golden.summary.jsonl")


def summarize(data: bytes) -> str:
    """Render a recording as text: one JSON record per line."""
    recording = read(data)
    summary = make_reader(io.BytesIO(data)).get_summary()
    assert summary is not None and summary.statistics is not None
    assert recording.info is not None

    records: list[dict[str, Any]] = [
        {"record": "recording", **recording.info.model_dump(mode="json")}
    ]
    for channel in summary.channels.values():
        records.append(
            {
                "record": "channel",
                "topic": channel.topic,
                "schema": summary.schemas[channel.schema_id].name,
                "encoding": channel.message_encoding,
                "messages": summary.statistics.channel_message_counts.get(channel.id, 0),
                "metadata": channel.metadata,
            }
        )
    records.extend(
        {"record": "episode", **episode.model_dump(mode="json")} for episode in recording.episodes()
    )
    table = recording.frames(COMPLETED, rate_hz=1 / TICK)
    records.append({"record": "frames", **table.model_dump(mode="json", exclude={"frames"})})
    records.extend({"record": "frame", **frame.model_dump(mode="json")} for frame in table.frames)
    records.append(
        {
            "record": "end",
            "refusals": [refusal.model_dump(mode="json") for refusal in recording.refusals or ()],
            "damage": list(recording.damage),
        }
    )
    return "".join(json.dumps(record) + "\n" for record in records)


def test_the_golden_recording_matches_its_committed_summary(
    golden_run: GoldenRun, tmp_path: Path
) -> None:
    actual = summarize(golden_run.data)

    committed = SUMMARY.read_text(encoding="utf-8") if SUMMARY.exists() else ""
    if actual != committed:
        regenerated = tmp_path / SUMMARY.name
        regenerated.write_text(actual, encoding="utf-8")
        pytest.fail(
            f"the golden recording no longer matches {SUMMARY.name}. If the change is "
            f"intended, review the regenerated summary and copy it over: {regenerated}"
        )


def test_the_golden_episode_has_the_expected_outcome_evidence_and_duration(
    golden: Recording,
) -> None:
    episode = golden.episodes()[0]

    assert episode.episode_id == COMPLETED
    assert episode.task == "turn the head to the left"
    assert episode.outcome is OperationState.COMPLETED
    assert episode.outcome_recorded is True
    assert episode.evidence is ValueKind.SIMULATED
    assert episode.error is None
    assert episode.t_start == at(0.125)
    assert episode.duration_s == 1.0


def test_the_golden_episode_has_the_expected_frames(golden: Recording) -> None:
    table = golden.frames(COMPLETED, rate_hz=1 / TICK)

    assert table.joints == ("head.neck", "head.rothead", "leftArm.bicep")
    assert len(table.frames) == 9
    first, last = table.frames[0], table.frames[-1]
    assert (first.t_s, first.commanded, first.observed) == (0.0, (None,) * 3, (0.0, 0.0, 0.0))
    assert (last.t_s, last.commanded, last.observed) == (1.0, (None, 0.5, None), (0.0, 0.5, 0.0))
    assert last.commanded_kind[1] is ValueKind.COMMANDED
    assert last.observed_kind[1] is ValueKind.SIMULATED
