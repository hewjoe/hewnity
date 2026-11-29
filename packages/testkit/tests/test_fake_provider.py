"""Behaviour specific to the fake provider: its tick rule, its clock, and its event stream."""

import asyncio
import math
from collections.abc import Awaitable, Callable
from datetime import timedelta

import pytest
from hewnity_contracts import (
    JointMoveArgs,
    JointMoveRequest,
    OperationEvent,
    OperationState,
    Provider,
    ValueKind,
)
from hewnity_testkit import FakeHarness, FakeJoint, FakeProvider, ManualClock


def run(body: Callable[[FakeHarness], Awaitable[None]], harness: FakeHarness | None = None) -> None:
    h = harness or FakeHarness()

    async def main() -> None:
        await h.fake.start()
        await h.fake.arm("head")
        await body(h)

    asyncio.run(main())


def move(h: FakeHarness, target: float, **overrides: object) -> JointMoveRequest:
    data: dict[str, object] = {
        "robot_id": "test-robot",
        "principal": "operator:test",
        "issued_at": h.now(),
        "args": JointMoveArgs(targets={"head.rothead": target}),
    }
    data.update(overrides)
    return JointMoveRequest.model_validate(data)


async def position(h: FakeHarness) -> float:
    value = next(o for o in await h.fake.observe() if o.name == "head.rothead.position").value
    assert value is not None
    return value


def test_the_fake_satisfies_the_provider_protocol() -> None:
    assert isinstance(FakeHarness().fake, Provider)


def test_a_provider_needs_a_joint() -> None:
    with pytest.raises(ValueError, match="at least one joint"):
        FakeProvider(robot_id="test-robot", joints=(), clock=ManualClock())


def test_a_cancel_wins_over_completion_in_the_same_tick() -> None:
    async def body(h: FakeHarness) -> None:
        request = move(h, 0.4)
        await h.fake.submit(request)

        await h.fake.cancel(request.operation_id)
        await h.fake.advance(60.0)  # long enough to finish many times over

        last = (await h.fake.history(request.operation_id))[-1]
        assert last.state is OperationState.CANCELLED
        assert await position(h) == 0.0

    run(body)


def test_a_queued_operation_expires_if_its_window_passes_first() -> None:
    async def body(h: FakeHarness) -> None:
        request = move(h, 0.4, valid_until=h.now() + timedelta(seconds=1))
        first = await h.fake.submit(request)

        h.clock.advance(5.0)  # time passes with no control tick
        await h.fake.advance(1.0)

        last = (await h.fake.history(request.operation_id))[-1]
        assert first.state is OperationState.ACCEPTED
        assert last.state is OperationState.EXPIRED
        assert await position(h) == 0.0

    run(body)


def test_speed_is_capped_by_the_joint() -> None:
    slow = FakeJoint(name="head.rothead", lower=-1.0, upper=1.0, max_speed=0.1)

    async def body(h: FakeHarness) -> None:
        request = JointMoveRequest(
            robot_id="test-robot",
            principal="operator:test",
            issued_at=h.now(),
            args=JointMoveArgs(targets={"head.rothead": 1.0}, max_speed=5.0),
        )
        await h.fake.submit(request)

        await h.fake.advance(1.0)

        assert math.isclose(await position(h), 0.1)

    run(body, FakeHarness(joints=(slow,)))


def test_a_move_to_the_current_position_completes_at_once() -> None:
    async def body(h: FakeHarness) -> None:
        request = move(h, 0.0)
        await h.fake.submit(request)

        await h.fake.advance(0.0)

        states = [e.state for e in await h.fake.history(request.operation_id)]
        assert states == [
            OperationState.ACCEPTED,
            OperationState.RUNNING,
            OperationState.COMPLETED,
        ]

    run(body)


def test_watch_streams_every_event_through_the_last() -> None:
    async def body(h: FakeHarness) -> None:
        request = move(h, 0.3)
        await h.fake.submit(request)

        async def collect() -> list[OperationEvent]:
            return [event async for event in h.fake.watch(request.operation_id)]

        watcher = asyncio.create_task(collect())
        for _ in range(20):
            await h.fake.advance(0.1)
            await asyncio.sleep(0)
        events = await asyncio.wait_for(watcher, timeout=1.0)

        assert events == list(await h.fake.history(request.operation_id))
        assert events[0].state is OperationState.ACCEPTED
        assert events[-1].state is OperationState.COMPLETED
        assert events[-1].evidence is ValueKind.SIMULATED
        assert all(o.kind is ValueKind.SIMULATED for e in events for o in e.observations)

    run(body)


def test_a_released_joint_moves_again() -> None:
    async def body(h: FakeHarness) -> None:
        await h.fake.stall("head.rothead")
        request = move(h, 0.2)
        await h.fake.submit(request)
        await h.fake.advance(0.5)
        stuck = await position(h)

        await h.fake.release("head.rothead")
        await h.fake.advance(1.0)

        last = (await h.fake.history(request.operation_id))[-1]
        assert stuck == 0.0
        assert last.state is OperationState.COMPLETED
        assert math.isclose(await position(h), 0.2)

    run(body)
