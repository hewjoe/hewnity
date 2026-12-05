"""The recorder: writes the contract types to one self-describing MCAP file."""

import json
from collections import Counter
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from types import TracebackType
from typing import IO, Any, Self
from uuid import UUID

from hewnity_contracts import (
    CATALOG,
    CONTRACT_VERSION,
    Contract,
    MetricSpec,
    Observation,
    OperationEvent,
    OperationRequest,
    OperationState,
    ProviderInfo,
    operation_request_json_schema,
)
from mcap.well_known import MessageEncoding, SchemaEncoding
from mcap.writer import LIBRARY_IDENTIFIER, Writer

from .gate import Gate, Placement, claims_measurement
from .layout import (
    EVENT_SCHEMA,
    EVENT_TOPIC,
    FORMAT,
    JOINT_KEY,
    METRIC_KEY,
    OBSERVATION_SCHEMA,
    RECORDER_VERSION,
    RECORDING_METADATA,
    REFUSALS_METADATA,
    REQUEST_SCHEMA,
    REQUEST_TOPIC,
    observation_topic,
    to_ns,
)
from .models import RecordingInfo, Refusal, RefusalReason

_EVIDENCE = "operation.event.evidence"


class Recorder:
    """Writes operation requests, operation events, and observations to one MCAP file.

    The recorder has no clock: each message is logged at the time its value carries, so
    the same input always gives the same file.

    Nothing is refused by raising. A value the recorder may not write is left out and
    counted in `refusals`, and the counts are written into the file on `close`:

    - An observation is written only when its name maps to a metric in the catalog, in
      the catalog's unit. Media, and anything the catalog classes as personal, is written
      only with `allow_media`.
    - On a virtual target nothing labelled `measured` is written.
    - A request is always written. An event is written with any refused observations
      removed from it. It is refused whole, and counted under `operation.event.evidence`,
      only when its evidence claims a measurement on a virtual target.

    A request, and every change of an operation's state, is flushed to the output as it
    is written (flushed, not fsynced). Progress updates and observations are buffered
    until then, a full chunk, or `close`. A file that is never closed is still readable
    up to the last flush.
    """

    def __init__(
        self,
        output: str | Path | IO[bytes],
        provider: ProviderInfo,
        *,
        catalog: Iterable[MetricSpec] = CATALOG,
        allow_media: bool = False,
    ) -> None:
        self._info = RecordingInfo(
            format=FORMAT,
            robot_id=provider.robot_id,
            target=provider.target,
            contract_version=CONTRACT_VERSION,
            provider_id=provider.id,
            provider_version=provider.version,
            recorder_version=RECORDER_VERSION,
            media_allowed=allow_media,
        )
        self._gate = Gate(catalog, provider.target, allow_media=allow_media)
        self._refused: Counter[tuple[RefusalReason, str]] = Counter()
        self._observation_channels: dict[tuple[str, str | None], int] = {}
        self._states: dict[UUID, OperationState] = {}  # of operations still under way
        self._closed = False

        # A file the recorder opens is its own, from here until `close`.
        self._owned: IO[bytes] | None = None
        if isinstance(output, (str, Path)):
            output = self._owned = Path(output).open("wb")  # noqa: SIM115
        # The data-section checksum also covers the records outside chunks, such as the
        # metadata that says which target the values came from.
        self._writer = Writer(output, enable_data_crcs=True)
        self._writer.start(library=f"hewnity-data/{RECORDER_VERSION} {LIBRARY_IDENTIFIER}")
        self._writer.add_metadata(
            RECORDING_METADATA,
            {
                key: value if isinstance(value, str) else json.dumps(value)
                for key, value in self._info.model_dump(mode="json").items()
            },
        )
        self._request_channel = self._writer.register_channel(
            REQUEST_TOPIC,
            MessageEncoding.JSON,
            self._schema(REQUEST_SCHEMA, operation_request_json_schema()),
        )
        self._event_channel = self._writer.register_channel(
            EVENT_TOPIC,
            MessageEncoding.JSON,
            self._schema(EVENT_SCHEMA, OperationEvent.model_json_schema()),
        )
        self._observation_schema = self._schema(OBSERVATION_SCHEMA, Observation.model_json_schema())

    @property
    def refusals(self) -> tuple[Refusal, ...]:
        """What was refused so far, by reason and name."""
        return tuple(
            Refusal(reason=reason, name=name, count=count)
            for (reason, name), count in sorted(self._refused.items())
        )

    def write_request(self, request: OperationRequest) -> None:
        self._require_open()
        self._write(self._request_channel, request.issued_at, request)
        self._writer.flush()

    def write_event(self, event: OperationEvent) -> None:
        self._require_open()
        if claims_measurement(self._info.target, event.evidence):
            self._refuse(RefusalReason.MEASURED_ON_VIRTUAL_TARGET, _EVIDENCE)
            return
        admitted = tuple(o for o in event.observations if self._admit(o) is not None)
        if len(admitted) != len(event.observations):
            event = event.model_copy(update={"observations": admitted})
        self._write(self._event_channel, event.at, event)
        if self._states.get(event.operation_id) is not event.state:
            self._writer.flush()
        if event.terminal:
            self._states.pop(event.operation_id, None)
        else:
            self._states[event.operation_id] = event.state

    def write_observation(self, observation: Observation) -> None:
        self._require_open()
        placement = self._admit(observation)
        if placement is not None:
            self._write(self._channel_for(placement), observation.observed_at, observation)

    def close(self) -> None:
        """Write the refusal counts and the MCAP summary. Closing twice is harmless."""
        if self._closed:
            return
        self._closed = True
        self._writer.flush()  # so the counts follow everything they cover
        self._writer.add_metadata(
            REFUSALS_METADATA, {f"{r.reason.value}:{r.name}": str(r.count) for r in self.refusals}
        )
        self._writer.finish()
        if self._owned is not None:
            self._owned.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def _schema(self, name: str, schema: dict[str, Any]) -> int:
        data = json.dumps(schema, sort_keys=True).encode()
        return self._writer.register_schema(name, SchemaEncoding.JSONSchema, data)

    def _channel_for(self, placement: Placement) -> int:
        metric = placement.metric
        key = (metric.name, placement.joint)
        channel = self._observation_channels.get(key)
        if channel is None:
            metadata = {
                METRIC_KEY: metric.name,
                "unit": metric.unit.value,
                "tier": metric.tier.value,
                "privacy": metric.privacy.value,
            }
            if placement.joint is not None:
                metadata[JOINT_KEY] = placement.joint
            channel = self._writer.register_channel(
                observation_topic(metric.tier, metric.name, placement.joint),
                MessageEncoding.JSON,
                self._observation_schema,
                metadata,
            )
            self._observation_channels[key] = channel
        return channel

    def _admit(self, observation: Observation) -> Placement | None:
        decision = self._gate.decide(observation)
        if isinstance(decision, RefusalReason):
            self._refuse(decision, observation.name)
            return None
        return decision

    def _refuse(self, reason: RefusalReason, name: str) -> None:
        self._refused[(reason, name)] += 1

    def _require_open(self) -> None:
        if self._closed:
            raise ValueError("the recording is closed")

    def _write(self, channel: int, moment: datetime, value: Contract) -> None:
        time = to_ns(moment)
        self._writer.add_message(
            channel, log_time=time, data=value.model_dump_json().encode(), publish_time=time
        )
