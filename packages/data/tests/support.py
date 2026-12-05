"""Shared test support: builders, a session that records the fake provider, and the golden run.

Everything here is synthetic. Time moves only when a session ticks, and operation IDs are
fixed, so the same script always gives the same recording.
"""

import asyncio
import io
import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from hewnity_contracts import (
    JointMoveArgs,
    JointMoveRequest,
    Observation,
    OperationEvent,
    OperationRequest,
    OperationState,
    ProviderInfo,
    Target,
    Unit,
    ValueKind,
)
from hewnity_data import Recorder, Recording, read_recording
from hewnity_data.layout import OBSERVATION_SCHEMA, RECORDING_METADATA
from hewnity_testkit import FakeHarness
from mcap.writer import Writer

TICK = 0.125  # seconds. Exact in binary, so the fake's positions and times are exact.
ROBOT = "test-robot"
START = datetime(2026, 1, 1, tzinfo=UTC)  # where the manual clock starts

# The operations of the golden run, one per outcome.
COMPLETED = UUID(int=1)
CANCELLED = UUID(int=2)
REJECTED = UUID(int=3)
EXPIRED = UUID(int=4)
FAILED = UUID(int=5)
LOST = UUID(int=6)


def at(seconds: float) -> datetime:
    """A time this many seconds after the manual clock's start."""
    return START + timedelta(seconds=seconds)


def provider_info(target: Target = Target.FAKE) -> ProviderInfo:
    hardware = target is Target.HARDWARE
    return ProviderInfo(
        id="synthetic",
        version="0.0.0",
        target=target,
        robot_id=ROBOT,
        capabilities=("joint.move",),
        position_evidence=ValueKind.MEASURED if hardware else ValueKind.SIMULATED,
    )


def observation(
    name: str = "head.rothead.position",
    value: float | None = 0.0,
    *,
    seconds: float = 0.0,
    unit: Unit = Unit.RADIAN,
    kind: ValueKind = ValueKind.SIMULATED,
) -> Observation:
    return Observation(
        name=name,
        value=value,
        unit=unit,
        kind=ValueKind.UNKNOWN if value is None else kind,
        observed_at=at(seconds),
        source="synthetic",
    )


def move(
    operation_id: UUID,
    targets: dict[str, float],
    *,
    seconds: float = 0.0,
    task: str = "",
    max_speed: float | None = None,
    valid_for: float | None = None,
) -> JointMoveRequest:
    return JointMoveRequest(
        operation_id=operation_id,
        robot_id=ROBOT,
        principal="operator:test",
        issued_at=at(seconds),
        valid_until=None if valid_for is None else at(seconds + valid_for),
        task=task,
        args=JointMoveArgs(targets=targets, max_speed=max_speed),
    )


def event(
    operation_id: UUID,
    state: OperationState,
    *,
    seconds: float = 0.0,
    evidence: ValueKind | None = None,
    observations: Iterable[Observation] = (),
) -> OperationEvent:
    return OperationEvent.model_validate(
        {
            "operation_id": operation_id,
            "state": state,
            "at": at(seconds),
            "evidence": evidence,
            "observations": tuple(observations),
        }
    )


MEASURED = observation("head.rothead.position", 0.25, kind=ValueKind.MEASURED)
ESTIMATED = observation("head.neck.position", 0.1, kind=ValueKind.ESTIMATED)


def write_measured_move(recorder: Recorder) -> None:
    """One whole move reported the way hardware would: measured values and measured evidence."""
    recorder.write_request(move(COMPLETED, {"head.rothead": 0.25}))
    recorder.write_observation(MEASURED)
    recorder.write_observation(ESTIMATED)
    recorder.write_event(event(COMPLETED, OperationState.ACCEPTED))
    recorder.write_event(event(COMPLETED, OperationState.RUNNING, observations=(MEASURED,)))
    recorder.write_event(event(COMPLETED, OperationState.COMPLETED, evidence=ValueKind.MEASURED))


def record(
    write: Callable[[Recorder], None], info: ProviderInfo | None = None, *, close: bool = True
) -> bytes:
    """Return the bytes of a recording made by `write`. An unclosed one is what a crash leaves."""
    stream = io.BytesIO()
    recorder = Recorder(stream, info or provider_info())
    write(recorder)
    if close:
        recorder.close()
    return stream.getvalue()


def read(data: bytes) -> Recording:
    return read_recording(io.BytesIO(data))


def foreign_recording(target: str, observations: Iterable[str]) -> bytes:
    """A file in this package's layout that the recorder did not write.

    It stands for another writer, an edited file, or a later contract version. The
    observations are JSON text, written as given on one position channel.
    """
    stream = io.BytesIO()
    writer = Writer(stream)
    writer.start()
    writer.add_metadata(
        RECORDING_METADATA,
        {
            "format": "hewnity.recording/v0",
            "robot_id": ROBOT,
            "target": target,
            "contract_version": "0.1.0",
            "provider_id": "synthetic",
            "provider_version": "0.0.0",
            "recorder_version": "0.0.0",
            "media_allowed": "false",
        },
    )
    schema = writer.register_schema(
        OBSERVATION_SCHEMA, "jsonschema", json.dumps(Observation.model_json_schema()).encode()
    )
    channel = writer.register_channel(
        "/hewnity/telemetry/joint.position.observed/head.rothead",
        "json",
        schema,
        {"metric": "joint.position.observed", "joint": "head.rothead"},
    )
    for time, text in enumerate(observations):
        writer.add_message(channel, log_time=time, data=text.encode(), publish_time=time)
    writer.finish()
    return stream.getvalue()


class Session:
    """Drives the fake provider and copies everything it reports into a recorder.

    It keeps what it wrote, so a test can compare a recording with its input.
    """

    def __init__(self, recorder: Recorder, harness: FakeHarness) -> None:
        self.harness = harness
        self.requests: list[OperationRequest] = []
        self.events: list[OperationEvent] = []
        self.observations: list[Observation] = []
        self._recorder = recorder
        self._seen: dict[UUID, int] = {}

    def now(self) -> float:
        """Seconds since the manual clock's start."""
        return (self.harness.now() - START).total_seconds()

    async def start(self, *assemblies: str) -> None:
        await self.harness.provider.start()
        for assembly in assemblies:
            await self.harness.provider.arm(assembly)
        await self._observe()

    async def submit(self, request: OperationRequest) -> None:
        self.requests.append(request)
        self._recorder.write_request(request)
        self._seen.setdefault(request.operation_id, 0)
        await self.harness.provider.submit(request)
        await self._events()

    async def cancel(self, operation_id: UUID) -> None:
        await self.harness.provider.cancel(operation_id)
        await self._events()

    async def disconnect(self) -> None:
        await self.harness.disconnect()
        await self._events()

    async def tick(self, count: int = 1) -> None:
        for _ in range(count):
            await self.harness.advance(TICK)
            await self._events()
            await self._observe()

    async def _events(self) -> None:
        for operation_id, seen in self._seen.items():
            history = await self.harness.provider.history(operation_id)
            for new in history[seen:]:
                self.events.append(new)
                self._recorder.write_event(new)
            self._seen[operation_id] = len(history)

    async def _observe(self) -> None:
        for reported in await self.harness.provider.observe():
            self.observations.append(reported)
            self._recorder.write_observation(reported)


async def _golden_script(session: Session) -> None:
    """One operation per outcome, with telemetry every tick."""
    fake = session.harness.fake
    await session.start("head")
    await session.tick()

    # Completed: 0.5 rad at 0.5 rad/s is eight ticks, one second.
    await session.submit(
        move(
            COMPLETED,
            {"head.rothead": 0.5},
            seconds=session.now(),
            task="turn the head to the left",
            max_speed=0.5,
        )
    )
    await session.tick(8)

    # Cancelled: stopped after three ticks; the cancel is confirmed on the fourth.
    await session.submit(
        move(CANCELLED, {"head.neck": -1.0}, seconds=session.now(), task="nod down", max_speed=0.5)
    )
    await session.tick(3)
    await session.cancel(CANCELLED)
    await session.tick()

    # Rejected: outside the joint's limits.
    await session.submit(
        move(REJECTED, {"head.rothead": 5.0}, seconds=session.now(), task="turn too far")
    )
    await session.tick()

    # Expired: the request arrives after its validity window.
    await session.submit(
        move(
            EXPIRED,
            {"head.neck": 0.0},
            seconds=session.now() - 2.0,
            task="arrive too late",
            valid_for=1.0,
        )
    )

    # Failed: the joint stalls, and the fake gives up after two seconds.
    await fake.stall("head.rothead")
    await session.submit(
        move(FAILED, {"head.rothead": 0.0}, seconds=session.now(), task="turn the head back")
    )
    await session.tick(16)
    await fake.release("head.rothead")

    # Outcome unknown: the connection is lost two ticks into a move.
    await session.submit(move(LOST, {"head.neck": 0.5}, seconds=session.now(), task="nod up"))
    await session.tick(2)
    await session.disconnect()
    await session.tick()  # telemetry with no connection: every value is unknown


@dataclass(frozen=True)
class GoldenRun:
    """The golden recording and exactly what was written into it."""

    data: bytes
    requests: tuple[OperationRequest, ...]
    events: tuple[OperationEvent, ...]
    observations: tuple[Observation, ...]


def record_golden() -> GoldenRun:
    """Run the golden script against a new fake provider and return the recording."""
    stream = io.BytesIO()
    harness = FakeHarness(robot_id=ROBOT)
    with Recorder(stream, harness.provider.info) as recorder:
        session = Session(recorder, harness)
        asyncio.run(_golden_script(session))
    return GoldenRun(
        data=stream.getvalue(),
        requests=tuple(session.requests),
        events=tuple(session.events),
        observations=tuple(session.observations),
    )
