"""Ownership: one principal at a time writes to an assembly, whatever surface it uses."""

import asyncio
import math
from datetime import timedelta

from hewnity_contracts import ErrorCode, OperationState
from hewnity_core import Caller, EventSource, Step

from .support import (
    AGENT,
    OPERATOR,
    Bench,
    assembly,
    decision,
    last_reported,
    run,
    steps,
)

OPERATOR_IN_BROWSER = Caller(principal=OPERATOR.principal, surface="api")


async def both_armed_and_agent_granted(b: Bench) -> None:
    await b.supervisor.arm(OPERATOR, "head")
    await b.supervisor.arm(OPERATOR, "leftArm")
    await b.supervisor.grant(
        OPERATOR,
        grantee=AGENT.principal,
        assemblies=["head", "leftArm"],
        max_speed=1.0,
        valid_for=timedelta(minutes=5),
    )


def test_a_second_principal_on_a_busy_joint_is_refused_before_dispatch() -> None:
    async def scenario(b: Bench) -> None:
        await both_armed_and_agent_granted(b)
        first = await b.move(OPERATOR, {"head.rothead": 1.0}, max_speed=0.25)
        await b.harness.advance(0.2)

        second = await b.move(AGENT, {"head.rothead": -1.0}, max_speed=1.0)
        finished = await b.finish(first.operation_id)

        refusal = last_reported(second)
        assert refusal.event.state is OperationState.REJECTED
        assert refusal.event.error is ErrorCode.RESOURCE_BUSY
        assert refusal.event.message == (
            "head is owned by operator:joe, which has an unfinished operation on it"
        )
        assert refusal.source is EventSource.SUPERVISOR
        assert steps(second) == [Step.REQUESTED, Step.REFUSED]
        assert not await b.reached_provider(second.operation_id)
        assert finished.state is OperationState.COMPLETED
        assert math.isclose(await b.position("head.rothead"), 1.0), "the second request interfered"

    run(scenario)


def test_owning_an_assembly_covers_the_joints_the_owner_is_not_moving() -> None:
    async def scenario(b: Bench) -> None:
        await both_armed_and_agent_granted(b)
        await b.move(AGENT, {"head.rothead": 1.0}, max_speed=0.25)

        second = await b.move(OPERATOR, {"head.neck": 0.5})
        await b.harness.advance(1.0)

        assert second.last_event is not None
        assert second.last_event.error is ErrorCode.RESOURCE_BUSY
        assert second.last_event.message == (
            "head is owned by agent:conversation, which has an unfinished operation on it"
        )
        assert not await b.reached_provider(second.operation_id)
        assert await b.position("head.neck") == 0.0

    run(scenario)


def test_the_owner_writing_twice_to_one_joint_is_refused_by_the_provider() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        first = await b.move(OPERATOR, {"head.rothead": 1.0}, max_speed=0.25)
        await b.harness.advance(0.2)

        second = await b.move(OPERATOR_IN_BROWSER, {"head.rothead": -1.0})
        finished = await b.finish(first.operation_id)

        refusal = last_reported(second)
        assert refusal.event.state is OperationState.REJECTED
        assert refusal.event.error is ErrorCode.RESOURCE_BUSY
        assert refusal.source is EventSource.PROVIDER, (
            "the provider decides whether a joint is busy"
        )
        assert steps(second) == [Step.REQUESTED, Step.VALIDATED, Step.DISPATCHED]
        assert second.surface == "api"
        assert finished.state is OperationState.COMPLETED
        assert math.isclose(await b.position("head.rothead"), 1.0), "the second request interfered"

    run(scenario)


def test_the_owner_may_move_another_joint_of_its_assembly_from_any_surface() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        await b.move(OPERATOR, {"head.rothead": 1.0}, max_speed=0.25)

        second = await b.move(OPERATOR_IN_BROWSER, {"head.neck": 0.5})
        finished = await b.finish(second.operation_id)

        assert second.state is OperationState.ACCEPTED
        assert finished.state is OperationState.COMPLETED
        assert math.isclose(await b.position("head.neck"), 0.5)

    run(scenario)


def test_another_assembly_is_free_for_another_principal() -> None:
    async def scenario(b: Bench) -> None:
        await both_armed_and_agent_granted(b)
        await b.move(OPERATOR, {"head.rothead": 1.0}, max_speed=0.25)

        record = await b.move(AGENT, {"leftArm.bicep": 0.5}, max_speed=1.0)
        status = await b.supervisor.status(OPERATOR)

        assert record.state is OperationState.ACCEPTED
        assert assembly(status, "head").owner == "operator:joe"
        assert assembly(status, "leftArm").owner == "agent:conversation"

    run(scenario)


def test_a_request_across_two_assemblies_needs_both_free() -> None:
    async def scenario(b: Bench) -> None:
        await both_armed_and_agent_granted(b)
        await b.move(OPERATOR, {"leftArm.bicep": 1.0}, max_speed=0.25)

        record = await b.move(AGENT, {"head.rothead": 0.5, "leftArm.bicep": 0.2}, max_speed=1.0)
        await b.harness.advance(1.0)

        assert record.last_event is not None
        assert record.last_event.error is ErrorCode.RESOURCE_BUSY
        assert await b.position("head.rothead") == 0.0, "half of a refused request ran"

    run(scenario)


def test_ownership_ends_when_the_operation_ends() -> None:
    async def scenario(b: Bench) -> None:
        await both_armed_and_agent_granted(b)
        first = await b.move(OPERATOR, {"head.rothead": 0.2})
        await b.finish(first.operation_id)
        free = assembly(await b.supervisor.status(OPERATOR), "head")

        second = await b.move(AGENT, {"head.neck": 0.5}, max_speed=1.0)
        owned = assembly(await b.supervisor.status(OPERATOR), "head")

        assert free.owner is None
        assert second.state is OperationState.ACCEPTED
        assert owned.owner == "agent:conversation"
        assert decision(second, Step.VALIDATED).checks[-1].detail == (
            "head owned by agent:conversation"
        )

    run(scenario)


def test_a_cancelled_operation_releases_its_assembly_only_once_it_has_stopped() -> None:
    async def scenario(b: Bench) -> None:
        await both_armed_and_agent_granted(b)
        first = await b.move(OPERATOR, {"head.rothead": 1.0}, max_speed=0.25)
        await b.harness.advance(0.2)

        await b.supervisor.cancel(OPERATOR, first.operation_id)
        while_cancelling = await b.move(AGENT, {"head.neck": 0.5}, max_speed=1.0)
        await b.harness.advance(0.1)
        after = await b.move(AGENT, {"head.neck": 0.5}, max_speed=1.0)

        assert while_cancelling.last_event is not None
        assert while_cancelling.last_event.error is ErrorCode.RESOURCE_BUSY
        assert after.state is OperationState.ACCEPTED

    run(scenario)


def test_two_requests_at_the_same_moment_cannot_both_take_an_assembly() -> None:
    async def scenario(b: Bench) -> None:
        await both_armed_and_agent_granted(b)

        records = await asyncio.gather(
            b.move(OPERATOR, {"head.rothead": 0.5}),
            b.move(AGENT, {"head.neck": 0.5}, max_speed=1.0),
        )

        states = sorted(record.state or "" for record in records)
        refused = next(r for r in records if r.state is OperationState.REJECTED)
        assert states == [OperationState.ACCEPTED, OperationState.REJECTED]
        assert refused.last_event is not None
        assert refused.last_event.error is ErrorCode.RESOURCE_BUSY
        assert not await b.reached_provider(refused.operation_id)

    run(scenario)
