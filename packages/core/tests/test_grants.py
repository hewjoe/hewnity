"""Grants: an agent or teleop principal moves only inside what an operator lent it."""

import math
from collections.abc import Awaitable, Callable, Sequence
from datetime import timedelta

import pytest
from hewnity_contracts import ErrorCode, JointMoveRequest, OperationState
from hewnity_core import (
    Caller,
    EventSource,
    Grant,
    InvalidRequest,
    Step,
    Supervisor,
    SupervisorError,
)

from .support import (
    AGENT,
    NOT_OPERATORS,
    OPERATOR,
    SECOND_AGENT,
    Bench,
    decision,
    last_reported,
    run,
    steps,
)

MINUTE = timedelta(minutes=1)


async def grant_head(b: Bench, *, max_speed: float = 0.5, valid_for: timedelta = MINUTE) -> Grant:
    return await b.supervisor.grant(
        OPERATOR,
        grantee=AGENT.principal,
        assemblies=["head"],
        max_speed=max_speed,
        valid_for=valid_for,
    )


async def assert_refused(
    b: Bench, caller: Caller, targets: dict[str, float], *, max_speed: float | None = None
) -> str:
    """Submit a move that must be refused as unauthorized, and check that nothing moves."""
    before = await b.positions()

    record = await b.move(caller, targets, max_speed=max_speed)
    await b.harness.advance(1.0)

    reported = last_reported(record)
    assert reported.event.state is OperationState.REJECTED
    assert reported.event.error is ErrorCode.UNAUTHORIZED
    assert reported.source is EventSource.SUPERVISOR
    assert steps(record) == [Step.REQUESTED, Step.REFUSED]
    assert not await b.reached_provider(record.operation_id)
    assert await b.positions() == before, "a refused request moved a joint"
    return reported.event.message


@pytest.mark.parametrize("caller", NOT_OPERATORS)
def test_without_a_grant_nothing_moves(caller: Caller) -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")

        why = await assert_refused(b, caller, {"head.rothead": 0.4})

        assert why == f"{caller.principal} holds no grant"

    run(scenario)


def test_an_agent_moves_inside_its_grant_and_the_record_says_who_granted_it() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        grant = await grant_head(b)

        accepted = await b.move(AGENT, {"head.rothead": 0.4}, max_speed=0.2)
        record = await b.finish(accepted.operation_id)

        assert accepted.state is OperationState.ACCEPTED
        assert record.state is OperationState.COMPLETED
        assert math.isclose(await b.position("head.rothead"), 0.4)
        assert record.request.principal == "agent:conversation"
        assert record.granted_by == "operator:joe"
        assert decision(record, Step.VALIDATED).grant == grant

    run(scenario)


def test_a_grant_says_what_it_covers() -> None:
    async def scenario(b: Bench) -> None:
        grant = await b.supervisor.grant(
            OPERATOR,
            grantee="teleop:gamepad",
            assemblies=["leftArm", "head", "head"],
            max_speed=0.3,
            valid_for=timedelta(minutes=5),
        )
        status = await b.supervisor.status(AGENT)

        assert grant.grantee == "teleop:gamepad"
        assert grant.granted_by == "operator:joe"
        assert grant.assemblies == ("head", "leftArm")
        assert grant.max_speed == 0.3
        assert grant.issued_at == b.harness.now()
        assert grant.expires_at == b.harness.now() + timedelta(minutes=5)
        assert status.grants == (grant,)

    run(scenario)


def test_an_expired_grant_is_rejected_and_nothing_moves() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        grant = await grant_head(b)
        b.harness.clock.advance(59)
        in_time = await b.move(AGENT, {"head.rothead": 0.1}, max_speed=0.5)
        await b.finish(in_time.operation_id)
        b.harness.clock.advance((grant.expires_at - b.harness.now()).total_seconds())
        asked_at = b.harness.now()

        why = await assert_refused(b, AGENT, {"head.rothead": 0.4})

        assert in_time.state is OperationState.ACCEPTED
        assert asked_at == grant.expires_at, "a grant has ended at its expiry time, not after"
        assert why == f"the grant from operator:joe expired at {grant.expires_at.isoformat()}"
        assert (await b.supervisor.status(AGENT)).grants == ()

    run(scenario)


def test_a_grant_for_another_assembly_is_rejected_and_nothing_moves() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        await b.supervisor.arm(OPERATOR, "leftArm")
        await b.supervisor.grant(
            OPERATOR,
            grantee=AGENT.principal,
            assemblies=["leftArm"],
            max_speed=0.5,
            valid_for=MINUTE,
        )

        why = await assert_refused(b, AGENT, {"head.rothead": 0.4})

        assert why == "the grant from operator:joe covers leftArm, not head"

    run(scenario)


def test_a_request_must_fit_inside_the_grant_entirely() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        await b.supervisor.arm(OPERATOR, "leftArm")
        await grant_head(b)

        why = await assert_refused(b, AGENT, {"head.rothead": 0.4, "leftArm.bicep": 0.4})

        assert why == "the grant from operator:joe covers head, not leftArm"

    run(scenario)


def test_a_speed_above_the_ceiling_is_rejected_and_nothing_moves() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        await grant_head(b, max_speed=0.2)

        grant = (await b.supervisor.status(AGENT)).grants[0]
        why = await assert_refused(b, AGENT, {"head.rothead": 0.4}, max_speed=0.25)
        (refused,) = b.store.records()

        assert why == "the grant from operator:joe allows at most 0.2 rad/s, not 0.25"
        assert decision(refused, Step.REFUSED).grant == grant, "the record shows the grant judged"
        assert refused.granted_by is None, "nothing ran under it"

    run(scenario)


def test_the_ceiling_itself_is_allowed() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        await grant_head(b, max_speed=0.2)

        record = await b.move(AGENT, {"head.rothead": 1.0}, max_speed=0.2)
        await b.harness.advance(1.0)

        assert record.state is OperationState.ACCEPTED
        assert math.isclose(await b.position("head.rothead"), 0.2)

    run(scenario)


def test_a_request_that_names_no_speed_cannot_pass_the_ceiling() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        await grant_head(b, max_speed=0.2)  # the fake's own default speed is 0.5 rad/s

        record = await b.move(AGENT, {"head.rothead": 1.0})
        await b.harness.advance(1.0)

        assert record.state is OperationState.ACCEPTED
        assert isinstance(record.request, JointMoveRequest)
        assert record.request.args.max_speed == 0.2
        assert decision(record, Step.REQUESTED).note == (
            "no speed was named; capped at the grant's 0.2 rad/s"
        )
        assert math.isclose(await b.position("head.rothead"), 0.2)

    run(scenario)


@pytest.mark.parametrize("caller", NOT_OPERATORS)
def test_only_an_operator_issues_a_grant(caller: Caller) -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")

        with pytest.raises(SupervisorError) as raised:
            await b.supervisor.grant(
                caller,
                grantee=caller.principal,
                assemblies=["head"],
                max_speed=1.0,
                valid_for=MINUTE,
            )

        assert raised.value.code is ErrorCode.UNAUTHORIZED
        assert (await b.supervisor.status(caller)).grants == ()
        await assert_refused(b, caller, {"head.rothead": 0.4})

    run(scenario)


def test_an_agent_can_neither_widen_nor_extend_nor_revoke_a_grant() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        await b.supervisor.arm(OPERATOR, "leftArm")
        grant = await grant_head(b, max_speed=0.2)

        with pytest.raises(SupervisorError) as widened:
            await b.supervisor.grant(
                AGENT,
                grantee=AGENT.principal,
                assemblies=["head", "leftArm"],
                max_speed=5.0,
                valid_for=timedelta(days=1),
            )
        with pytest.raises(SupervisorError) as for_a_friend:
            await b.supervisor.grant(
                AGENT,
                grantee=SECOND_AGENT.principal,
                assemblies=["head"],
                max_speed=5.0,
                valid_for=MINUTE,
            )
        with pytest.raises(SupervisorError) as revoked:
            await b.supervisor.revoke(AGENT, AGENT.principal)

        assert widened.value.code is ErrorCode.UNAUTHORIZED
        assert for_a_friend.value.code is ErrorCode.UNAUTHORIZED
        assert revoked.value.code is ErrorCode.UNAUTHORIZED
        assert (await b.supervisor.status(AGENT)).grants == (grant,)
        await assert_refused(b, AGENT, {"leftArm.bicep": 0.4})
        await assert_refused(b, AGENT, {"head.rothead": 0.4}, max_speed=5.0)
        await assert_refused(b, SECOND_AGENT, {"head.rothead": 0.4})

    run(scenario)


def test_a_grant_must_be_well_formed() -> None:
    async def scenario(b: Bench) -> None:
        async def issue(
            grantee: str = AGENT.principal,
            assemblies: Sequence[str] = ("head",),
            max_speed: float = 0.5,
            valid_for: timedelta = MINUTE,
        ) -> Grant:
            return await b.supervisor.grant(
                OPERATOR,
                grantee=grantee,
                assemblies=assemblies,
                max_speed=max_speed,
                valid_for=valid_for,
            )

        malformed: list[Callable[[], Awaitable[Grant]]] = [
            lambda: issue(grantee="operator:sam"),
            lambda: issue(grantee="nobody"),
            lambda: issue(assemblies=()),
            lambda: issue(assemblies=("not a name",)),
            lambda: issue(max_speed=0.0),
            lambda: issue(max_speed=math.inf),
            lambda: issue(valid_for=timedelta(0)),
        ]
        for attempt in malformed:
            with pytest.raises(InvalidRequest):
                await attempt()
        with pytest.raises(SupervisorError) as unknown:
            await issue(assemblies=("tail",))

        assert unknown.value.code is ErrorCode.UNKNOWN_TARGET
        assert (await b.supervisor.status(OPERATOR)).grants == ()

    run(scenario)


def test_a_new_grant_replaces_the_old_one() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        await b.supervisor.arm(OPERATOR, "leftArm")
        await b.supervisor.grant(
            OPERATOR,
            grantee=AGENT.principal,
            assemblies=["head", "leftArm"],
            max_speed=0.5,
            valid_for=MINUTE,
        )
        narrower = await b.supervisor.grant(
            OPERATOR,
            grantee=AGENT.principal,
            assemblies=["leftArm"],
            max_speed=0.1,
            valid_for=MINUTE,
        )

        await assert_refused(b, AGENT, {"head.rothead": 0.4})
        await assert_refused(b, AGENT, {"leftArm.bicep": 0.4}, max_speed=0.5)

        assert (await b.supervisor.status(OPERATOR)).grants == (narrower,)

    run(scenario)


def test_a_revoked_grant_stops_new_operations() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        grant = await grant_head(b)

        ended = await b.supervisor.revoke(OPERATOR, AGENT.principal)
        why = await assert_refused(b, AGENT, {"head.rothead": 0.4})

        assert ended == grant
        assert why == "agent:conversation holds no grant"
        assert (await b.supervisor.status(OPERATOR)).grants == ()
        assert await b.supervisor.revoke(OPERATOR, AGENT.principal) is None

    run(scenario)


def test_an_operation_cannot_start_after_its_grant_has_ended() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        grant = await grant_head(b, valid_for=timedelta(seconds=10))
        b.harness.clock.advance(9)

        record = await b.supervisor.submit(
            AGENT, "joint.move", {"targets": {"head.rothead": 0.4}}, valid_for=timedelta(seconds=30)
        )
        b.harness.clock.advance(5)  # the grant ends while the operation waits to start
        await b.harness.advance(1.0)
        after = await b.supervisor.record(AGENT, record.operation_id)

        assert record.state is OperationState.ACCEPTED
        assert record.request.valid_until == grant.expires_at
        assert after.state is OperationState.EXPIRED
        assert await b.position("head.rothead") == 0.0

    run(scenario)


def test_a_grant_does_not_arm() -> None:
    async def scenario(b: Bench) -> None:
        await grant_head(b)
        before = await b.positions()

        record = await b.move(AGENT, {"head.rothead": 0.4}, max_speed=0.2)
        await b.harness.advance(1.0)

        assert record.last_event is not None
        assert record.last_event.error is ErrorCode.NOT_ARMED
        assert not await b.reached_provider(record.operation_id)
        assert await b.positions() == before

    run(scenario)


def test_grants_do_not_survive_a_restart() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        await grant_head(b)
        await b.supervisor.aclose()

        restarted = Supervisor(b.provider, b.store, b.harness.clock)
        record = await restarted.submit(AGENT, "joint.move", {"targets": {"head.rothead": 0.4}})

        assert (await restarted.status(OPERATOR)).grants == ()
        assert record.last_event is not None
        assert record.last_event.error is ErrorCode.UNAUTHORIZED
        assert not await b.reached_provider(record.operation_id)
        await restarted.aclose()

    run(scenario)
