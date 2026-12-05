"""A supervisor on the fake provider and the manual clock, and what the tests ask of it.

Time moves only when a test advances it. Every value here is simulated.
"""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass
from uuid import UUID, uuid4

from hewnity_contracts import (
    ErrorCode,
    Observation,
    OperationEvent,
    OperationRequest,
    Provider,
    ProviderError,
    ProviderInfo,
    ProviderStatus,
)
from hewnity_core import (
    AssemblyView,
    Caller,
    Decision,
    MemoryStore,
    OperationRecord,
    OperationStore,
    Reported,
    Step,
    Supervisor,
    SupervisorPolicy,
    SupervisorStatus,
)
from hewnity_testkit import FakeHarness

OPERATOR = Caller(principal="operator:joe", surface="cli")
SECOND_OPERATOR = Caller(principal="operator:sam", surface="api")
AGENT = Caller(principal="agent:conversation", surface="mcp")
SECOND_AGENT = Caller(principal="agent:planner", surface="mcp")
TELEOP = Caller(principal="teleop:gamepad", surface="api")
SYSTEM = Caller(principal="system:recorder", surface="api")
NOT_OPERATORS = (AGENT, TELEOP, SYSTEM)

_STEP = 0.05
_TIMEOUT = 120.0


class Tampered:
    """Wraps a provider so a test can break or hold one of its calls."""

    def __init__(self, inner: Provider) -> None:
        self._inner = inner
        self.calls: list[str] = []  # every provider method the supervisor called, in order
        self.submit_gate: asyncio.Event | None = None  # holds a request before the provider
        self.reply_gate: asyncio.Event | None = None  # holds the provider's answer
        self.submit_error: Exception | None = None
        self.history_error: ProviderError | None = None
        self.watch_ends_early = False

    @property
    def info(self) -> ProviderInfo:
        return self._inner.info

    async def start(self) -> None:
        self.calls.append("start")
        await self._inner.start()

    async def stop(self) -> None:
        self.calls.append("stop")
        await self._inner.stop()

    async def status(self) -> ProviderStatus:
        self.calls.append("status")
        return await self._inner.status()

    async def arm(self, assembly: str) -> None:
        self.calls.append("arm")
        await self._inner.arm(assembly)

    async def disarm(self, assembly: str) -> None:
        self.calls.append("disarm")
        await self._inner.disarm(assembly)

    async def submit(self, request: OperationRequest) -> OperationEvent:
        self.calls.append("submit")
        if self.submit_error is not None:
            raise self.submit_error
        if self.submit_gate is not None:
            await self.submit_gate.wait()
        first = await self._inner.submit(request)
        if self.reply_gate is not None:
            await self.reply_gate.wait()
        return first

    async def cancel(self, operation_id: UUID) -> None:
        self.calls.append("cancel")
        await self._inner.cancel(operation_id)

    async def history(self, operation_id: UUID) -> Sequence[OperationEvent]:
        self.calls.append("history")
        if self.history_error is not None:
            raise self.history_error
        return await self._inner.history(operation_id)

    async def watch(self, operation_id: UUID) -> AsyncIterator[OperationEvent]:
        self.calls.append("watch")
        async for event in self._inner.watch(operation_id):
            if self.watch_ends_early:
                return
            yield event

    async def observe(self) -> Sequence[Observation]:
        self.calls.append("observe")
        return await self._inner.observe()


class BrokenStore:
    """A memory store a test can make refuse writes, as a full disk would."""

    def __init__(self) -> None:
        self._inner = MemoryStore()
        self.refuse: Callable[[Decision | Reported], bool] | None = None

    def begin(self, request: OperationRequest) -> None:
        self._inner.begin(request)

    def append(self, operation_id: UUID, entry: Decision | Reported) -> None:
        if self.refuse is not None and self.refuse(entry):
            raise OSError("no space left on device")
        self._inner.append(operation_id, entry)

    def get(self, operation_id: UUID) -> OperationRecord | None:
        return self._inner.get(operation_id)

    def records(self) -> tuple[OperationRecord, ...]:
        return self._inner.records()


@dataclass
class Bench:
    harness: FakeHarness
    store: OperationStore
    supervisor: Supervisor
    provider: Provider

    async def move(
        self,
        caller: Caller,
        targets: dict[str, float],
        *,
        max_speed: float | None = None,
        task: str = "",
    ) -> OperationRecord:
        args: dict[str, object] = {"targets": targets}
        if max_speed is not None:
            args["max_speed"] = max_speed
        return await self.supervisor.submit(caller, "joint.move", args, task=task)

    async def finish(self, operation_id: UUID) -> OperationRecord:
        """Let time pass until the operation ends, and return its record."""
        waited = 0.0
        while True:
            record = await self.supervisor.record(OPERATOR, operation_id)
            if record.terminal:
                return record
            assert waited < _TIMEOUT, f"still '{record.state}' after {_TIMEOUT} s"
            await self.harness.advance(_STEP)
            waited += _STEP

    async def position(self, joint: str) -> float:
        return (await self.positions())[joint]

    async def positions(self) -> dict[str, float]:
        found: dict[str, float] = {}
        for observation in await self.harness.provider.observe():
            assert observation.value is not None, f"{observation.name} is unknown"
            found[observation.name.removesuffix(".position")] = observation.value
        return found

    async def reached_provider(self, operation_id: UUID) -> bool:
        """Whether the fake provider was ever handed this operation."""
        try:
            await self.harness.provider.history(operation_id)
        except ProviderError as error:
            assert error.code is ErrorCode.UNKNOWN_OPERATION
            return False
        return True

    async def settle(self) -> None:
        """Give background tasks a few turns of the event loop. No time passes."""
        for _ in range(10):
            await asyncio.sleep(0)


Scenario = Callable[[Bench], Awaitable[None]]


def run(
    scenario: Scenario,
    *,
    store: OperationStore | None = None,
    policy: SupervisorPolicy | None = None,
    wrap: Callable[[Provider], Provider] | None = None,
    new_id: Callable[[], UUID] = uuid4,
    hours_later: float = 0.0,
) -> None:
    """Start the fake provider, build a supervisor over it, and run one scenario.

    `hours_later` moves the clock on before anything starts, which is how a test says
    that this process began after an earlier one stopped.
    """
    harness = FakeHarness()
    harness.clock.advance(hours_later * 3600)
    provider = harness.provider if wrap is None else wrap(harness.provider)
    kept = MemoryStore() if store is None else store

    async def main() -> None:
        await harness.provider.start()
        supervisor = Supervisor(provider, kept, harness.clock, policy=policy, new_id=new_id)
        try:
            await scenario(Bench(harness, kept, supervisor, provider))
        finally:
            await supervisor.aclose()
            await harness.provider.stop()

    asyncio.run(main())


def run_tampered(
    scenario: Callable[[Bench, Tampered], Awaitable[None]], *, store: OperationStore | None = None
) -> None:
    """Run one scenario over a provider the test can break, hold, or watch being called."""
    made: list[Tampered] = []

    def wrap(provider: Provider) -> Provider:
        made.append(Tampered(provider))
        return made[0]

    async def with_it(bench: Bench) -> None:
        await scenario(bench, made[0])

    run(with_it, wrap=wrap, store=store)


def assembly(status: SupervisorStatus, name: str) -> AssemblyView:
    return next(view for view in status.assemblies if view.name == name)


def decision(record: OperationRecord, step: Step) -> Decision:
    return next(d for d in record.decisions if d.step is step)


def steps(record: OperationRecord) -> list[Step]:
    return [d.step for d in record.decisions]


def last_reported(record: OperationRecord) -> Reported:
    """The latest event in a record, with who produced it."""
    return next(entry for entry in reversed(record.entries) if isinstance(entry, Reported))
