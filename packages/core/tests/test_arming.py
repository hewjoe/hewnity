"""Arming: who may arm, what the supervisor counts as armed, and when arming ends."""

from datetime import timedelta

import pytest
from hewnity_contracts import ArmState, ErrorCode, OperationState
from hewnity_core import (
    Caller,
    EventSource,
    InvalidRequest,
    Step,
    Supervisor,
    SupervisorError,
    SupervisorPolicy,
)

from .support import (
    AGENT,
    NOT_OPERATORS,
    OPERATOR,
    SECOND_OPERATOR,
    Bench,
    Tampered,
    assembly,
    last_reported,
    run,
    run_tampered,
    steps,
)

TEN_MINUTES = 600.0


async def provider_arm_state(b: Bench, name: str) -> ArmState:
    status = await b.harness.provider.status()
    return next(a.arm_state for a in status.assemblies if a.name == name)


def test_an_operator_arms_and_status_says_who_and_until_when() -> None:
    async def scenario(b: Bench) -> None:
        view = await b.supervisor.arm(OPERATOR, "head")
        status = await b.supervisor.status(AGENT)

        head = assembly(status, "head")
        assert view == head
        assert head.arm_state is ArmState.ARMED
        assert head.armed_by == "operator:joe"
        assert head.armed_at == b.harness.now()
        assert head.disarms_at == b.harness.now() + timedelta(minutes=10)
        assert head.owner is None
        assert assembly(status, "leftArm").arm_state is ArmState.DISARMED
        assert assembly(status, "leftArm").armed_by is None

    run(scenario)


@pytest.mark.parametrize("caller", NOT_OPERATORS)
def test_only_an_operator_arms(caller: Caller) -> None:
    async def scenario(b: Bench, provider: Tampered) -> None:
        with pytest.raises(SupervisorError) as raised:
            await b.supervisor.arm(caller, "head")

        assert raised.value.code is ErrorCode.UNAUTHORIZED
        assert provider.calls == [], "a refused arm reached the provider"
        assert await provider_arm_state(b, "head") is ArmState.DISARMED
        assert assembly(await b.supervisor.status(caller), "head").armed_by is None

    run_tampered(scenario)


@pytest.mark.parametrize("caller", NOT_OPERATORS)
def test_only_an_operator_disarms(caller: Caller) -> None:
    async def scenario(b: Bench, provider: Tampered) -> None:
        await b.supervisor.arm(OPERATOR, "head")

        with pytest.raises(SupervisorError) as raised:
            await b.supervisor.disarm(caller, "head")

        assert raised.value.code is ErrorCode.UNAUTHORIZED
        assert "disarm" not in provider.calls, "a refused disarm reached the provider"
        assert await provider_arm_state(b, "head") is ArmState.ARMED
        assert assembly(await b.supervisor.status(caller), "head").armed_by == "operator:joe"

    run_tampered(scenario)


def test_any_operator_may_disarm_what_another_armed() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")

        view = await b.supervisor.disarm(SECOND_OPERATOR, "head")

        assert view.arm_state is ArmState.DISARMED
        assert view.armed_by is None
        assert view.note == "disarmed by operator:sam"

    run(scenario)


def test_motion_on_a_disarmed_assembly_is_rejected_before_dispatch() -> None:
    async def scenario(b: Bench) -> None:
        before = await b.positions()

        record = await b.move(OPERATOR, {"head.rothead": 0.4})
        await b.harness.advance(1.0)

        last = record.last_event
        assert last is not None
        assert last.state is OperationState.REJECTED
        assert last.error is ErrorCode.NOT_ARMED
        assert last.message == "head is disarmed"
        assert steps(record) == [Step.REQUESTED, Step.REFUSED]
        assert not await b.reached_provider(record.operation_id)
        assert await b.positions() == before

    run(scenario)


def test_disarming_stops_motion_and_the_record_says_why() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        moving = await b.move(OPERATOR, {"head.rothead": 1.0}, max_speed=0.1)
        await b.harness.advance(1.0)

        await b.supervisor.disarm(OPERATOR, "head")
        record = await b.supervisor.record(OPERATOR, moving.operation_id)
        held = await b.position("head.rothead")
        await b.harness.advance(1.0)

        last = record.last_event
        assert last is not None
        assert last.state is OperationState.FAILED
        assert last.error is ErrorCode.NOT_ARMED
        assert 0.0 < held < 1.0
        assert await b.position("head.rothead") == held
        again = await b.move(OPERATOR, {"head.rothead": 1.0})
        assert again.last_event is not None
        assert again.last_event.error is ErrorCode.NOT_ARMED
        assert again.last_event.message == "head is disarmed: disarmed by operator:joe"

    run(scenario)


def test_arming_expires_after_ten_idle_minutes() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        b.harness.clock.advance(TEN_MINUTES - 1)
        still = assembly(await b.supervisor.status(OPERATOR), "head")
        b.harness.clock.advance(1)
        before = await b.positions()

        record = await b.move(OPERATOR, {"head.rothead": 0.4})
        await b.harness.advance(1.0)

        last = record.last_event
        assert still.armed_by == "operator:joe"
        assert last is not None
        assert last.state is OperationState.REJECTED
        assert last.error is ErrorCode.NOT_ARMED
        assert last.message == "head is disarmed: its arming expired after 600 s idle"
        assert not await b.reached_provider(record.operation_id)
        assert await provider_arm_state(b, "head") is ArmState.DISARMED
        assert await b.positions() == before

    run(scenario)


def test_tick_disarms_an_idle_assembly_with_nobody_calling() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        await b.supervisor.arm(OPERATOR, "leftArm")
        b.harness.clock.advance(TEN_MINUTES)

        await b.supervisor.tick()

        assert await provider_arm_state(b, "head") is ArmState.DISARMED
        assert await provider_arm_state(b, "leftArm") is ArmState.DISARMED

    run(scenario)


def test_an_assembly_in_use_stays_armed_and_idles_from_when_its_operation_ends() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        slow = await b.move(OPERATOR, {"head.rothead": 1.0}, max_speed=0.001)
        await b.harness.advance(TEN_MINUTES + 100)
        in_use = assembly(await b.supervisor.status(OPERATOR), "head")

        await b.supervisor.cancel(OPERATOR, slow.operation_id)
        await b.harness.advance(0.1)
        ended_at = b.harness.now()
        b.harness.clock.advance(TEN_MINUTES - 1)
        idle = assembly(await b.supervisor.status(OPERATOR), "head")
        b.harness.clock.advance(1)
        expired = assembly(await b.supervisor.status(OPERATOR), "head")

        assert in_use.armed_by == "operator:joe"
        assert in_use.owner == "operator:joe"
        assert in_use.disarms_at is None
        assert idle.armed_by == "operator:joe"
        assert idle.disarms_at == ended_at + timedelta(minutes=10)
        assert expired.armed_by is None
        assert expired.arm_state is ArmState.DISARMED
        assert expired.note == "its arming expired after 600 s idle"

    run(scenario)


def test_a_refused_request_does_not_keep_an_assembly_armed() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        b.harness.clock.advance(TEN_MINUTES - 1)

        refused = await b.move(AGENT, {"head.rothead": 0.4})
        b.harness.clock.advance(1)
        head = assembly(await b.supervisor.status(OPERATOR), "head")

        assert refused.state is OperationState.REJECTED
        assert head.armed_by is None

    run(scenario)


def test_a_request_the_provider_refuses_does_not_keep_an_assembly_armed() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        b.harness.clock.advance(TEN_MINUTES - 1)

        refused = await b.move(OPERATOR, {"head.rothead": 5.0})  # outside the joint's limits
        b.harness.clock.advance(1)
        head = assembly(await b.supervisor.status(OPERATOR), "head")

        assert last_reported(refused).event.error is ErrorCode.OUT_OF_RANGE
        assert last_reported(refused).source is EventSource.PROVIDER
        assert head.armed_by is None

    run(scenario)


def test_the_idle_limit_can_be_turned_off() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        b.harness.clock.advance(24 * 3600)

        record = await b.move(OPERATOR, {"head.rothead": 0.4})

        assert record.state is OperationState.ACCEPTED

    run(scenario, policy=SupervisorPolicy(idle_disarm_after=None))


def test_an_assembly_armed_behind_the_supervisor_is_not_commandable() -> None:
    async def scenario(b: Bench) -> None:
        await b.harness.provider.arm("head")
        before = await b.positions()

        record = await b.move(OPERATOR, {"head.rothead": 0.4})
        await b.harness.advance(1.0)
        head = assembly(await b.supervisor.status(OPERATOR), "head")

        last = record.last_event
        assert last is not None
        assert last.error is ErrorCode.NOT_ARMED
        assert last.message == "head was not armed through the supervisor; arm it again"
        assert not await b.reached_provider(record.operation_id)
        assert await b.positions() == before
        assert head.arm_state is ArmState.ARMED, "status still says what the provider reports"
        assert head.armed_by is None

        await b.supervisor.arm(OPERATOR, "head")
        assert (await b.move(OPERATOR, {"head.rothead": 0.4})).state is OperationState.ACCEPTED

    run(scenario)


def test_an_assembly_disarmed_behind_the_supervisor_is_seen_as_disarmed() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        await b.harness.provider.disarm("head")  # a stop that did not come through the supervisor

        head = assembly(await b.supervisor.status(OPERATOR), "head")
        record = await b.move(OPERATOR, {"head.rothead": 0.4})

        assert head.arm_state is ArmState.DISARMED
        assert head.armed_by is None
        assert head.note == "the provider reports it disarmed"
        assert record.last_event is not None
        assert record.last_event.error is ErrorCode.NOT_ARMED
        assert last_reported(record).source is EventSource.SUPERVISOR
        assert not await b.reached_provider(record.operation_id)

    run(scenario)


def test_a_new_provider_session_needs_arming_again() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        await b.harness.disconnect()
        await b.harness.reconnect()
        await b.harness.provider.arm("head")  # armed again, but not through the supervisor
        before = await b.positions()

        record = await b.move(OPERATOR, {"head.rothead": 0.4})
        await b.harness.advance(1.0)

        last = record.last_event
        assert last is not None
        assert last.error is ErrorCode.NOT_ARMED
        assert last.message == ("head is disarmed: the provider session it was armed in has ended")
        assert not await b.reached_provider(record.operation_id)
        assert await b.positions() == before

    run(scenario)


def test_a_restarted_supervisor_needs_arming_again() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        await b.supervisor.aclose()
        restarted = Supervisor(b.provider, b.store, b.harness.clock)
        before = await b.positions()

        record = await restarted.submit(OPERATOR, "joint.move", {"targets": {"head.rothead": 0.4}})
        await b.harness.advance(1.0)

        assert await provider_arm_state(b, "head") is ArmState.ARMED, "the provider never stopped"
        assert record.last_event is not None
        assert record.last_event.error is ErrorCode.NOT_ARMED
        assert not await b.reached_provider(record.operation_id)
        assert await b.positions() == before
        await restarted.aclose()

    run(scenario)


def test_a_disconnected_provider_is_reported_unavailable() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        await b.harness.disconnect()

        record = await b.move(OPERATOR, {"head.rothead": 0.4})
        status = await b.supervisor.status(OPERATOR)

        last = record.last_event
        assert last is not None
        assert last.state is OperationState.REJECTED
        assert last.error is ErrorCode.PROVIDER_UNAVAILABLE
        assert last_reported(record).source is EventSource.SUPERVISOR
        assert not status.connected
        assert assembly(status, "head").arm_state is ArmState.UNKNOWN
        with pytest.raises(SupervisorError) as raised:
            await b.supervisor.arm(OPERATOR, "head")
        assert raised.value.code is ErrorCode.PROVIDER_UNAVAILABLE

    run(scenario)


def test_disarm_always_reaches_the_provider() -> None:
    async def scenario(b: Bench) -> None:
        await b.harness.provider.arm("head")  # the supervisor believes head is disarmed

        view = await b.supervisor.disarm(OPERATOR, "head")

        assert view.arm_state is ArmState.DISARMED
        assert await provider_arm_state(b, "head") is ArmState.DISARMED

    run(scenario)


def test_an_unknown_or_malformed_assembly_is_an_error() -> None:
    async def scenario(b: Bench) -> None:
        with pytest.raises(SupervisorError) as unknown:
            await b.supervisor.arm(OPERATOR, "tail")
        with pytest.raises(SupervisorError) as unknown_disarm:
            await b.supervisor.disarm(OPERATOR, "tail")
        with pytest.raises(InvalidRequest):
            await b.supervisor.arm(OPERATOR, "not a name")

        assert unknown.value.code is ErrorCode.UNKNOWN_TARGET
        assert unknown_disarm.value.code is ErrorCode.UNKNOWN_TARGET
        assert [a.name for a in (await b.supervisor.status(OPERATOR)).assemblies] == [
            "head",
            "leftArm",
        ]

    run(scenario)
