"""Follows each dispatched operation until it ends, and knows who owns what meanwhile.

This is the only code that hands a request to the provider or reads an operation's
events back. An operation is "live" from the moment its assemblies are claimed until
its terminal event is in the record. The principal behind a live operation owns the
assemblies it claimed.

The provider stays the authority on what happened. Its history is copied into the
record; its event stream is used only as a signal that the history has grown. When the
provider can no longer say what became of an operation, the record ends as
`outcome_unknown` rather than guessing.
"""

import asyncio
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass, field
from uuid import UUID

from hewnity_contracts import (
    ErrorCode,
    OperationEvent,
    OperationRequest,
    OperationState,
    Provider,
    ProviderError,
)

from .clock import Clock
from .journal import Journal
from .logs import failure
from .record import EventSource, Step


@dataclass
class Live:
    """An operation that has claimed assemblies and has not been seen to end."""

    request: OperationRequest
    assemblies: frozenset[str]
    answered: asyncio.Event = field(default_factory=asyncio.Event)  # the dispatch returned
    seen: int = 0  # how many of the provider's events are in the record
    state: OperationState | None = None
    accepted: bool = False  # whether the provider ever took it on


class Tracker:
    def __init__(
        self,
        provider: Provider,
        journal: Journal,
        clock: Clock,
        on_end: Callable[[Live, OperationEvent], None],
    ) -> None:
        self._provider = provider
        self._journal = journal
        self._clock = clock
        self._on_end = on_end
        self._live: dict[UUID, Live] = {}
        self._watchers: dict[UUID, asyncio.Task[None]] = {}
        self._changed = asyncio.Event()
        self.closed = False

    # Ownership

    def owner(self, assembly: str) -> str | None:
        """The principal with an unfinished operation on this assembly, if any."""
        for live in self._live.values():
            if assembly in live.assemblies:
                return live.request.principal
        return None

    def claim(self, request: OperationRequest, assemblies: frozenset[str]) -> Live:
        """Take these assemblies for this request. Call it with no await since the check."""
        live = Live(request=request, assemblies=assemblies)
        self._live[request.operation_id] = live
        return live

    def release(self, live: Live) -> None:
        """Give back a claim for a request that was never sent."""
        self._live.pop(live.request.operation_id, None)
        live.answered.set()

    # Dispatch

    async def dispatch(self, live: Live) -> None:
        """Hand a claimed request to the provider, record its answer, and follow it."""
        operation_id = live.request.operation_id
        try:
            first = await self._provider.submit(live.request)
        except asyncio.CancelledError:
            # The caller gave up while the provider was taking the request. The provider
            # may have it all the same, so it is followed like any other.
            live.answered.set()
            self._watch(operation_id)
            raise
        except Exception as error:
            # The contract says `submit` does not raise. If it does, nobody knows whether
            # the request reached an actuator, and the record must say exactly that.
            code = error.code if isinstance(error, ProviderError) else ErrorCode.INTERNAL
            failure("dispatch failed", live.request)
            live.answered.set()
            self._lose(operation_id, code, "the provider failed while taking the operation")
            return
        live.answered.set()
        self._absorb(operation_id, (first,))
        if operation_id in self._live and not self.closed:
            self._watch(operation_id)

    async def answered(self, operation_id: UUID) -> None:
        """Wait until the provider has answered this operation's dispatch, if it is in flight."""
        live = self._live.get(operation_id)
        if live is not None:
            await live.answered.wait()

    # Keeping the record current

    async def sync(self, operation_id: UUID) -> None:
        """Copy the provider's events for one unfinished operation into the record."""
        live = self._live.get(operation_id)
        if live is None or not live.answered.is_set():
            return
        try:
            history = await self._provider.history(operation_id)
        except ProviderError as error:
            self._lose(operation_id, error.code, "the provider could not report on the operation")
            return
        self._absorb(operation_id, history)

    async def sync_all(self) -> None:
        for operation_id in tuple(self._live):
            await self.sync(operation_id)

    def follow(self, operation_id: UUID) -> AsyncIterator[OperationEvent]:
        """Every event in one operation's record, from the first through its terminal one."""
        self._journal.require(operation_id)
        return self._follow(operation_id)

    async def aclose(self) -> None:
        """Stop following. Unfinished operations stay unfinished in the store."""
        self.closed = True
        watchers = tuple(self._watchers.values())
        for watcher in watchers:
            watcher.cancel()
        await asyncio.gather(*watchers, return_exceptions=True)
        self._wake()

    # Internals

    def _absorb(self, operation_id: UUID, history: Sequence[OperationEvent]) -> None:
        """Add to the record whatever the provider has reported that it does not hold yet."""
        live = self._live.get(operation_id)
        if live is None:
            return
        for event in history[live.seen :]:
            progress = event.state is OperationState.RUNNING and live.state is event.state
            # Counted only once it is written, so an event the store refused is tried again.
            self._journal.report(live.request, event, EventSource.PROVIDER, progress=progress)
            live.seen += 1
            live.state = event.state
            live.accepted = live.accepted or event.state is OperationState.ACCEPTED
            if event.terminal:
                self._end(live, event)
                break
        self._wake()

    def _lose(self, operation_id: UUID, code: ErrorCode, why: str) -> None:
        """End a record as `outcome_unknown`: the supervisor can no longer follow it."""
        live = self._live.get(operation_id)
        if live is None:
            return
        self._journal.decide(live.request, Step.LOST_TRACK, note=why, error=code)
        unknown = OperationEvent(
            operation_id=operation_id,
            state=OperationState.OUTCOME_UNKNOWN,
            at=self._clock.now(),
            error=code,
            message=why,
        )
        self._journal.report(live.request, unknown, EventSource.SUPERVISOR)
        self._end(live, unknown)
        self._wake()

    def _end(self, live: Live, last: OperationEvent) -> None:
        """Release what an operation held, now that its terminal event is recorded."""
        del self._live[live.request.operation_id]
        self._on_end(live, last)

    def _watch(self, operation_id: UUID) -> None:
        self._watchers[operation_id] = asyncio.create_task(self._watching(operation_id))

    async def _watching(self, operation_id: UUID) -> None:
        """Keep one record current while its operation runs, whether or not anyone reads it.

        When the provider's stream ends or fails with the operation still unfinished,
        the outcome can no longer be established, and the record says so.
        """
        code = ErrorCode.PROVIDER_UNAVAILABLE
        try:
            try:
                # The stream only says "something changed". The history is what is recorded.
                async for _ in self._provider.watch(operation_id):
                    await self.sync(operation_id)
                await self.sync(operation_id)
            except ProviderError as error:
                code = error.code
            except Exception:
                code = ErrorCode.INTERNAL
                self._log_failure("watch failed", operation_id)
            self._lose(operation_id, code, "the provider stopped reporting on the operation")
        except Exception:
            # The record itself could not be written. The operation stays live, and the
            # next handler that looks at it tries again.
            self._log_failure("record not written", operation_id)
        finally:
            self._watchers.pop(operation_id, None)

    def _log_failure(self, what: str, operation_id: UUID) -> None:
        live = self._live.get(operation_id)
        failure(what, None if live is None else live.request)

    async def _follow(self, operation_id: UUID) -> AsyncIterator[OperationEvent]:
        await self.sync(operation_id)
        sent = 0
        while True:
            events = self._journal.require(operation_id).events
            if sent < len(events):
                event = events[sent]
                sent += 1
                yield event
                if event.terminal:
                    return
            elif self.closed:
                return
            else:
                await self._changed.wait()

    def _wake(self) -> None:
        """Wake everyone following an operation."""
        self._changed.set()
        self._changed.clear()
