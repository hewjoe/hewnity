"""Cancelling: an operator may cancel anything; anyone else only what they asked for."""

import asyncio
import math
from datetime import timedelta
from uuid import uuid4

import pytest
from hewnity_contracts import ErrorCode, OperationState, check_history
from hewnity_core import Caller, OperationRecord, Step, SupervisorError

from .support import (
    AGENT,
    OPERATOR,
    SECOND_AGENT,
    SECOND_OPERATOR,
    TELEOP,
    Bench,
    Tampered,
    decision,
    run,
    run_tampered,
    steps,
)


async def armed_with_grants(b: Bench) -> None:
    await b.supervisor.arm(OPERATOR, "head")
    for grantee in (AGENT, SECOND_AGENT, TELEOP):
        await b.supervisor.grant(
            OPERATOR,
            grantee=grantee.principal,
            assemblies=["head"],
            max_speed=1.0,
            valid_for=timedelta(minutes=5),
        )


async def slow_move(b: Bench, caller: Caller) -> OperationRecord:
    """Start a move that takes four seconds, and let one second of it pass."""
    record = await b.move(caller, {"head.rothead": 1.0}, max_speed=0.25)
    assert record.state is OperationState.ACCEPTED
    await b.harness.advance(1.0)
    return record


def test_a_principal_cancels_its_own_operation() -> None:
    async def scenario(b: Bench) -> None:
        await armed_with_grants(b)
        moving = await slow_move(b, AGENT)

        asked = await b.supervisor.cancel(AGENT, moving.operation_id)
        await b.harness.advance(0.1)
        record = await b.supervisor.record(AGENT, moving.operation_id)
        held = await b.position("head.rothead")
        await b.harness.advance(1.0)

        cancel = decision(record, Step.CANCEL)
        assert asked.state is OperationState.CANCELLING, (
            "a cancel request is not a confirmed cancel"
        )
        assert record.state is OperationState.CANCELLED
        check_history(event.state for event in record.events)
        assert (cancel.principal, cancel.surface) == ("agent:conversation", "mcp")
        assert 0.0 < held < 1.0
        assert await b.position("head.rothead") == held, "the joint kept moving after the cancel"

    run(scenario)


@pytest.mark.parametrize(
    ("owner", "intruder"),
    [(OPERATOR, AGENT), (OPERATOR, TELEOP), (AGENT, SECOND_AGENT), (AGENT, TELEOP)],
)
def test_nobody_but_an_operator_cancels_someone_elses_operation(
    owner: Caller, intruder: Caller
) -> None:
    async def scenario(b: Bench, provider: Tampered) -> None:
        await armed_with_grants(b)
        moving = await slow_move(b, owner)

        with pytest.raises(SupervisorError) as raised:
            await b.supervisor.cancel(intruder, moving.operation_id)
        record = await b.finish(moving.operation_id)

        refused = decision(record, Step.CANCEL_REFUSED)
        assert raised.value.code is ErrorCode.UNAUTHORIZED
        assert (refused.principal, refused.surface) == (intruder.principal, intruder.surface)
        assert refused.at == moving.request.issued_at + timedelta(seconds=1)
        assert not refused.checks[0].ok
        assert Step.CANCEL not in steps(record)
        assert "cancel" not in provider.calls, "the refused cancel reached the provider"
        assert record.state is OperationState.COMPLETED
        assert math.isclose(await b.position("head.rothead"), 1.0), "the move did not finish"

    run_tampered(scenario)


@pytest.mark.parametrize("owner", [AGENT, TELEOP, SECOND_OPERATOR])
def test_an_operator_cancels_anyones_operation(owner: Caller) -> None:
    async def scenario(b: Bench) -> None:
        await armed_with_grants(b)
        moving = await slow_move(b, owner)

        await b.supervisor.cancel(OPERATOR, moving.operation_id)
        await b.harness.advance(0.1)
        record = await b.supervisor.record(owner, moving.operation_id)

        assert record.state is OperationState.CANCELLED
        assert decision(record, Step.CANCEL).principal == "operator:joe"
        assert record.request.principal == owner.principal

    run(scenario)


def test_cancelling_after_the_end_changes_nothing_and_is_still_recorded() -> None:
    async def scenario(b: Bench) -> None:
        await armed_with_grants(b)
        done = await b.finish((await b.move(OPERATOR, {"head.rothead": 0.2})).operation_id)
        history = await b.harness.provider.history(done.operation_id)

        record = await b.supervisor.cancel(OPERATOR, done.operation_id)
        await b.harness.advance(0.5)

        assert record.state is OperationState.COMPLETED
        assert record.events == done.events
        assert decision(record, Step.CANCEL).note == (
            "nothing to cancel: it had already ended as completed"
        )
        assert await b.harness.provider.history(done.operation_id) == history

    run(scenario)


def test_cancelling_a_refused_operation_never_reaches_the_provider() -> None:
    async def scenario(b: Bench) -> None:
        refused = await b.move(AGENT, {"head.rothead": 0.2})

        record = await b.supervisor.cancel(AGENT, refused.operation_id)

        assert record.state is OperationState.REJECTED
        assert steps(record) == [Step.REQUESTED, Step.REFUSED, Step.CANCEL]
        assert not await b.reached_provider(refused.operation_id)

    run(scenario)


def test_cancelling_an_unknown_operation_is_an_error() -> None:
    async def scenario(b: Bench) -> None:
        with pytest.raises(SupervisorError) as raised:
            await b.supervisor.cancel(OPERATOR, uuid4())

        assert raised.value.code is ErrorCode.UNKNOWN_OPERATION

    run(scenario)


def test_a_cancel_that_arrives_during_dispatch_waits_for_the_provider_and_then_wins() -> None:
    async def scenario(b: Bench, provider: Tampered) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        provider.submit_gate = asyncio.Event()

        dispatching = asyncio.create_task(b.move(OPERATOR, {"head.rothead": 1.0}))
        await b.settle()
        (in_flight,) = b.store.records()
        cancelling = asyncio.create_task(b.supervisor.cancel(OPERATOR, in_flight.operation_id))
        await b.settle()
        waited = not cancelling.done()
        provider.submit_gate.set()
        await dispatching
        await cancelling
        await b.harness.advance(60.0)
        record = await b.supervisor.record(OPERATOR, in_flight.operation_id)

        assert in_flight.state is None, "the provider had not answered yet"
        assert waited, "the cancel did not wait for the dispatch"
        assert record.state is OperationState.CANCELLED
        assert await b.position("head.rothead") == 0.0

    run_tampered(scenario)
