"""The reader: turns a recording back into contract values, episodes, and frames."""

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import IO
from uuid import UUID

from hewnity_contracts import (
    Observation,
    OperationEvent,
    OperationRequest,
    ValueKind,
    parse_operation_request_json,
)
from mcap.records import Channel, McapRecord, Message, Metadata, Schema
from mcap.stream_reader import StreamReader
from pydantic import ValidationError

from .episodes import histories, index_episodes
from .frames import build_frames
from .gate import claims_measurement
from .layout import (
    EVENT_SCHEMA,
    FORMAT,
    JOINT_KEY,
    METRIC_KEY,
    OBSERVATION_SCHEMA,
    RECORDING_METADATA,
    REFUSALS_METADATA,
    REQUEST_SCHEMA,
)
from .models import Episode, FrameTable, RecordingInfo, Refusal, Sample


@dataclass(frozen=True)
class Recording:
    """Everything that could be read from one recording, in the order it was written.

    `damage` lists what could not be read or does not fit together. It is empty for an
    intact recording. Whatever was readable is returned either way.
    """

    info: RecordingInfo | None
    requests: tuple[OperationRequest, ...]
    events: tuple[OperationEvent, ...]
    samples: tuple[Sample, ...]
    refusals: tuple[Refusal, ...] | None  # None when the recorder never closed the file
    damage: tuple[str, ...]

    @property
    def damaged(self) -> bool:
        return bool(self.damage)

    def episodes(self) -> tuple[Episode, ...]:
        """One episode per operation whose request is in the recording."""
        if self.info is None:
            return ()
        return index_episodes(self.info, self.requests, self.events)

    def frames(self, episode_id: UUID, *, rate_hz: float) -> FrameTable:
        """The frame table of one episode at the given rate. See `hewnity_data.frames`."""
        request = next((r for r in self.requests if r.operation_id == episode_id), None)
        if request is None:
            raise KeyError(f"no episode {episode_id}")
        history = histories(self.events).get(episode_id, [])
        return build_frames(request, history, self.samples, rate_hz=rate_hz)


def read_recording(source: str | Path | IO[bytes]) -> Recording:
    """Read a recording from a path or a binary stream.

    A file that is cut short, was never closed, or is corrupted does not raise. What can
    be read is returned, and `damage` says what happened.
    """
    if isinstance(source, (str, Path)):
        with Path(source).open("rb") as stream:
            return _read(stream)
    return _read(source)


def _read(stream: IO[bytes]) -> Recording:
    reading = _Reading()
    try:
        for record in StreamReader(stream, validate_crcs=True).records:
            reading.take(record)
    except Exception as error:
        # The container parser raises many types on bad bytes (its own, `struct.error`,
        # decompression errors). Whatever it raises while decoding the file is damage.
        detail = f"{type(error).__name__}: {error}".removesuffix(": ")
        reading.damage.append(
            f"the file could not be read to its end ({detail}); "
            "it was cut short, never closed, or corrupted"
        )
    return reading.result()


class _Reading:
    """Collects what one pass over the file yields."""

    def __init__(self) -> None:
        self.info: RecordingInfo | None = None
        self.refusals: tuple[Refusal, ...] | None = None
        self.requests: list[OperationRequest] = []
        self.events: list[OperationEvent] = []
        self.samples: list[Sample] = []
        self.damage: list[str] = []
        self._schemas: dict[int, Schema] = {}
        self._channels: dict[int, Channel] = {}
        self._undescribed = 0
        self._false_measurements = 0
        self._misfits: Counter[str] = Counter()  # by topic

    def take(self, record: McapRecord) -> None:
        if isinstance(record, Schema):
            self._schemas[record.id] = record
        elif isinstance(record, Channel):
            self._channels[record.id] = record
        elif isinstance(record, Metadata):
            self._metadata(record)
        elif isinstance(record, Message):
            self._message(record)

    def result(self) -> Recording:
        if self.info is None:
            self.damage.append(
                f"no usable '{RECORDING_METADATA}' metadata, so nothing was decoded: "
                f"this reader understands {FORMAT}"
            )
        if self._undescribed:
            self.damage.append(
                f"{self._undescribed} message(s) came before the recording's metadata "
                "and were not decoded"
            )
        if self._false_measurements:
            self.damage.append(
                f"{self._false_measurements} value(s) labelled 'measured' were withheld: "
                "the recording's target has no hardware"
            )
        # Counts only: a validation message quotes its input, and input can be personal.
        self.damage.extend(
            f"{count} message(s) on {topic} do not fit the contract type their channel names"
            for topic, count in sorted(self._misfits.items())
        )
        requested = {request.operation_id for request in self.requests}
        orphans = {e.operation_id for e in self.events if e.operation_id not in requested}
        if orphans:
            self.damage.append(
                f"{len(orphans)} operation(s) have events but no request in the recording, "
                "so they have no episode"
            )
        return Recording(
            info=self.info,
            requests=tuple(self.requests),
            events=tuple(self.events),
            samples=tuple(self.samples),
            refusals=self.refusals,
            damage=tuple(self.damage),
        )

    def _metadata(self, record: Metadata) -> None:
        try:
            if record.name == RECORDING_METADATA:
                self.info = RecordingInfo.model_validate(record.metadata)
            elif record.name == REFUSALS_METADATA:
                self.refusals = tuple(
                    Refusal.model_validate({"reason": reason, "name": name, "count": count})
                    for key, count in record.metadata.items()
                    for reason, _, name in [key.partition(":")]
                )
        except ValidationError:
            self.damage.append(f"the '{record.name}' metadata is not in the form this reader knows")

    def _message(self, record: Message) -> None:
        channel = self._channels.get(record.channel_id)
        schema = None if channel is None else self._schemas.get(channel.schema_id)
        if channel is None or schema is None:
            return  # not a channel this package writes
        if self.info is None:
            # Without the metadata the target is unknown, and with it what a kind may claim.
            self._undescribed += 1
            return
        try:
            if schema.name == REQUEST_SCHEMA:
                self.requests.append(parse_operation_request_json(record.data))
            elif schema.name == EVENT_SCHEMA:
                self._event(OperationEvent.model_validate_json(record.data))
            elif schema.name == OBSERVATION_SCHEMA:
                self._sample(channel, Observation.model_validate_json(record.data))
        except ValidationError:
            self._misfits[channel.topic] += 1

    def _event(self, event: OperationEvent) -> None:
        if self._is_false_measurement(event.evidence):
            return
        honest = tuple(o for o in event.observations if not self._is_false_measurement(o.kind))
        if len(honest) != len(event.observations):
            event = event.model_copy(update={"observations": honest})
        self.events.append(event)

    def _sample(self, channel: Channel, observation: Observation) -> None:
        if self._is_false_measurement(observation.kind):
            return
        self.samples.append(
            Sample.model_validate(
                {
                    "metric": channel.metadata.get(METRIC_KEY),
                    "joint": channel.metadata.get(JOINT_KEY),
                    "observation": observation,
                }
            )
        )

    def _is_false_measurement(self, kind: ValueKind | None) -> bool:
        """Count and report a value that claims a measurement on a virtual target."""
        if self.info is not None and claims_measurement(self.info.target, kind):
            self._false_measurements += 1
            return True
        return False
