"""The operation record: the envelope, every event, and the supervisor's decisions."""

import asyncio
import math
import re
from collections.abc import Mapping
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from hewnity_contracts import (
    ErrorCode,
    JointMoveArgs,
    OperationEvent,
    OperationState,
    ProviderError,
    ValueKind,
    check_history,
)
from hewnity_core import (
    Check,
    Decision,
    EventSource,
    InvalidRequest,
    OperationRecord,
    Reported,
    Step,
    SupervisorError,
)

from .support import (
    AGENT,
    OPERATOR,
    SECOND_OPERATOR,
    Bench,
    BrokenStore,
    Tampered,
    assembly,
    decision,
    last_reported,
    run,
    run_tampered,
    steps,
)

TASK = "look left"


def test_an_unauthorized_request_is_recorded_like_any_other_and_never_reaches_the_provider() -> (
    None
):
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        before = await b.positions()
        asked_at = b.harness.now()

        record = await b.move(AGENT, {"head.rothead": 0.4}, task=TASK)
        await b.harness.advance(1.0)

        requested, refused = record.decisions
        (event,) = record.events
        assert record.request.principal == "agent:conversation"
        assert record.request.task == TASK
        assert record.request.robot_id == "test-robot"
        assert requested.step is Step.REQUESTED
        assert (requested.principal, requested.surface) == ("agent:conversation", "mcp")
        assert requested.at == asked_at
        assert refused.step is Step.REFUSED
        assert refused.principal == "system:supervisor"
        assert refused.checks == (
            Check(name="authority", ok=False, detail="agent:conversation holds no grant"),
        )
        assert event.operation_id == record.operation_id
        assert event.state is OperationState.REJECTED
        assert event.error is ErrorCode.UNAUTHORIZED
        assert event.at == asked_at
        assert last_reported(record).source is EventSource.SUPERVISOR
        assert record.terminal
        assert not record.dispatched
        assert b.store.get(record.operation_id) == record
        assert await b.supervisor.record(OPERATOR, record.operation_id) == record
        assert not await b.reached_provider(record.operation_id)
        assert await b.positions() == before

    run(scenario)


def test_the_supervisor_builds_the_envelope() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        now = b.harness.now()

        record = await b.supervisor.submit(
            OPERATOR, "joint.move", JointMoveArgs(targets={"head.rothead": 0.4})
        )
        another = await b.supervisor.submit(OPERATOR, "joint.move", {"targets": {"head.neck": 0.1}})

        request = record.request
        assert request.robot_id == b.harness.provider.info.robot_id
        assert request.principal == "operator:joe"
        assert request.issued_at == now
        assert request.valid_until == now + timedelta(seconds=5)
        assert request.task == ""
        assert request.trace_id is not None
        assert re.fullmatch(r"[0-9a-f]{32}", request.trace_id)
        assert record.trace_id == request.trace_id
        assert record.surface == "cli"
        assert record.granted_by is None
        assert another.operation_id != record.operation_id
        assert another.trace_id != record.trace_id

    run(scenario)


def test_a_caller_may_name_the_window_the_task_and_the_trace() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        trace_id = uuid4().hex

        record = await b.supervisor.submit(
            OPERATOR,
            "joint.move",
            {"targets": {"head.rothead": 0.4}, "max_speed": 0.2},
            valid_for=timedelta(seconds=30),
            task=TASK,
            trace_id=trace_id,
        )

        assert record.request.valid_until == b.harness.now() + timedelta(seconds=30)
        assert record.request.task == TASK
        assert record.request.trace_id == trace_id

    run(scenario)


def test_a_request_that_names_no_window_must_start_within_five_seconds() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")

        accepted = await b.move(OPERATOR, {"head.rothead": 0.4})
        b.harness.clock.advance(5)  # time passes with no control tick
        await b.harness.advance(1.0)
        record = await b.supervisor.record(OPERATOR, accepted.operation_id)

        assert accepted.state is OperationState.ACCEPTED
        assert record.state is OperationState.EXPIRED
        assert await b.position("head.rothead") == 0.0, "an expired request moved a joint"

    run(scenario)


def test_input_that_is_not_a_request_is_raised_and_nothing_is_recorded() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        good: Mapping[str, object] = {"targets": {"head.rothead": 0.4}}
        malformed: list[tuple[str, Mapping[str, object]]] = [
            ("joint.wiggle", good),
            ("joint.move", {}),
            ("joint.move", {"targets": {}}),
            ("joint.move", {"targets": {"rothead": 0.4}}),
            ("joint.move", {"targets": {"head.rothead": math.nan}}),
            ("joint.move", {"targets": {"head.rothead": math.inf}}),
            ("joint.move", {"targets": {"head.rothead": 0.4}, "max_speed": -1.0}),
            ("joint.move", {"targets": {"head.rothead": 0.4}, "degrees": True}),
            ("navigation.go_to", good),
        ]

        for capability, args in malformed:
            with pytest.raises(InvalidRequest):
                await b.supervisor.submit(OPERATOR, capability, args)
        with pytest.raises(InvalidRequest):
            await b.supervisor.submit(OPERATOR, "joint.move", good, valid_for=timedelta(0))
        with pytest.raises(InvalidRequest):
            await b.supervisor.submit(OPERATOR, "joint.move", good, trace_id="not a trace id")
        await b.harness.advance(1.0)

        assert b.store.records() == ()
        assert await b.position("head.rothead") == 0.0

    run(scenario)


def test_the_record_holds_every_provider_event_in_order() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")

        accepted = await b.move(OPERATOR, {"head.rothead": 0.4}, max_speed=0.2)
        record = await b.finish(accepted.operation_id)

        history = await b.harness.provider.history(record.operation_id)
        reported = [entry for entry in record.entries if isinstance(entry, Reported)]
        assert record.events == tuple(history)
        assert len(history) > 3, "the move should have reported progress"
        assert all(entry.source is EventSource.PROVIDER for entry in reported)
        check_history(event.state for event in record.events)
        assert steps(record) == [Step.REQUESTED, Step.VALIDATED, Step.DISPATCHED]
        assert decision(record, Step.DISPATCHED).note == "fake@0.1.0"
        assert record.dispatched
        assert record.last_event is not None
        assert record.last_event.evidence is ValueKind.SIMULATED
        assert [check.name for check in decision(record, Step.VALIDATED).checks] == [
            "authority",
            "arming",
            "ownership",
        ]

    run(scenario)


def test_a_provider_refusal_is_recorded_as_the_providers() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")

        record = await b.move(OPERATOR, {"head.rothead": 5.0})
        unknown_joint = await b.move(OPERATOR, {"head.nothing": 0.0})

        reported = last_reported(record)
        assert reported.event.state is OperationState.REJECTED
        assert reported.event.error is ErrorCode.OUT_OF_RANGE
        assert reported.source is EventSource.PROVIDER
        assert record.dispatched
        assert last_reported(unknown_joint).event.error is ErrorCode.UNKNOWN_TARGET
        assert last_reported(unknown_joint).source is EventSource.PROVIDER
        assert assembly(await b.supervisor.status(OPERATOR), "head").owner is None

    run(scenario)


def test_an_assembly_the_robot_does_not_have_is_refused_before_dispatch() -> None:
    async def scenario(b: Bench) -> None:
        record = await b.move(OPERATOR, {"tail.wag": 0.1})

        reported = last_reported(record)
        assert reported.event.error is ErrorCode.UNKNOWN_TARGET
        assert reported.event.message == "no assembly named tail"
        assert reported.source is EventSource.SUPERVISOR

    run(scenario)


def test_a_capability_the_supervisor_cannot_scope_is_refused_before_dispatch() -> None:
    async def scenario(b: Bench) -> None:
        record = await b.supervisor.submit(
            OPERATOR, "navigation.go_to", {"x": 1.0, "y": 0.0, "yaw": 0.0}
        )

        reported = last_reported(record)
        assert reported.event.state is OperationState.REJECTED
        assert reported.event.error is ErrorCode.UNSUPPORTED
        assert reported.source is EventSource.SUPERVISOR
        assert not await b.reached_provider(record.operation_id)

    run(scenario)


def test_the_record_is_kept_current_when_nobody_reads_it() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        accepted = await b.move(OPERATOR, {"head.rothead": 0.2})

        await b.harness.advance(1.0)
        await b.settle()  # no handler is called: the store is read directly
        stored = b.store.get(accepted.operation_id)

        assert stored is not None
        assert stored.state is OperationState.COMPLETED
        assert stored.events == tuple(await b.harness.provider.history(accepted.operation_id))

    run(scenario)


def test_follow_yields_every_event_through_the_last() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        accepted = await b.move(OPERATOR, {"head.rothead": 0.3})

        async def collect() -> list[OperationEvent]:
            return [event async for event in b.supervisor.follow(AGENT, accepted.operation_id)]

        follower = asyncio.create_task(collect())
        for _ in range(20):
            await b.harness.advance(0.1)
            await b.settle()
        events = await asyncio.wait_for(follower, timeout=1.0)

        assert events == list(await b.harness.provider.history(accepted.operation_id))
        assert events[0].state is OperationState.ACCEPTED
        assert events[-1].state is OperationState.COMPLETED
        assert all(o.kind is ValueKind.SIMULATED for e in events for o in e.observations)

    run(scenario)


def test_following_a_refused_operation_yields_its_rejection_and_ends() -> None:
    async def scenario(b: Bench) -> None:
        refused = await b.move(AGENT, {"head.rothead": 0.3})

        events = [event async for event in b.supervisor.follow(AGENT, refused.operation_id)]

        assert [event.state for event in events] == [OperationState.REJECTED]

    run(scenario)


def test_following_ends_when_the_supervisor_closes() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        accepted = await b.move(OPERATOR, {"head.rothead": 0.3})

        async def collect() -> list[OperationEvent]:
            return [event async for event in b.supervisor.follow(AGENT, accepted.operation_id)]

        follower = asyncio.create_task(collect())
        await b.settle()
        await b.supervisor.aclose()
        events = await asyncio.wait_for(follower, timeout=1.0)

        assert [event.state for event in events] == [OperationState.ACCEPTED]

    run(scenario)


def test_reading_or_following_an_unknown_operation_is_an_error() -> None:
    async def scenario(b: Bench) -> None:
        with pytest.raises(SupervisorError) as read:
            await b.supervisor.record(OPERATOR, uuid4())
        with pytest.raises(SupervisorError) as followed:
            b.supervisor.follow(OPERATOR, uuid4())

        assert read.value.code is ErrorCode.UNKNOWN_OPERATION
        assert followed.value.code is ErrorCode.UNKNOWN_OPERATION

    run(scenario)


def test_a_record_survives_a_trip_through_json() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        await b.supervisor.grant(
            OPERATOR,
            grantee=AGENT.principal,
            assemblies=["head"],
            max_speed=0.5,
            valid_for=timedelta(minutes=1),
        )
        accepted = await b.move(AGENT, {"head.rothead": 0.4}, task=TASK)
        await b.harness.advance(0.5)
        await b.supervisor.cancel(OPERATOR, accepted.operation_id)
        record = await b.finish(accepted.operation_id)

        again = OperationRecord.model_validate_json(record.model_dump_json())

        assert again == record
        assert again.state is OperationState.CANCELLED
        assert again.granted_by == "operator:joe"

    run(scenario)


# When the supervisor can no longer follow an operation, it says the outcome is unknown.


async def assert_lost(b: Bench, operation_id: UUID, code: ErrorCode) -> OperationRecord:
    record = await b.supervisor.record(OPERATOR, operation_id)
    reported = last_reported(record)
    assert reported.event.state is OperationState.OUTCOME_UNKNOWN
    assert reported.event.error is code
    assert reported.source is EventSource.SUPERVISOR
    assert steps(record)[-1] is Step.LOST_TRACK
    head = assembly(await b.supervisor.status(OPERATOR), "head")
    assert head.owner is None
    assert head.armed_by is None, "after an unknown outcome an operator must arm again"
    again = await b.move(OPERATOR, {"head.neck": 0.1})
    assert again.last_event is not None
    assert again.last_event.error is ErrorCode.NOT_ARMED
    assert again.last_event.message == (
        "head is disarmed: an operation on it ended with an unknown outcome"
    )
    return record


def test_an_operation_the_provider_can_no_longer_report_on_ends_unknown() -> None:
    async def scenario(b: Bench, provider: Tampered) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        moving = await b.move(OPERATOR, {"head.rothead": 1.0}, max_speed=0.25)
        await b.harness.advance(1.0)
        await b.settle()

        provider.history_error = ProviderError(ErrorCode.UNKNOWN_OPERATION, "lost")
        record = await assert_lost(b, moving.operation_id, ErrorCode.UNKNOWN_OPERATION)

        assert [event.state for event in record.events[:3]] == [
            OperationState.ACCEPTED,
            OperationState.RUNNING,
            OperationState.RUNNING,
        ]

    run_tampered(scenario)


def test_an_operation_the_provider_stops_streaming_ends_unknown() -> None:
    async def scenario(b: Bench, provider: Tampered) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        provider.watch_ends_early = True

        moving = await b.move(OPERATOR, {"head.rothead": 1.0}, max_speed=0.25)
        await b.settle()

        await assert_lost(b, moving.operation_id, ErrorCode.PROVIDER_UNAVAILABLE)

    run_tampered(scenario)


@pytest.mark.parametrize(
    ("failure", "code"),
    [
        (ProviderError(ErrorCode.PROVIDER_UNAVAILABLE, "gone"), ErrorCode.PROVIDER_UNAVAILABLE),
        (RuntimeError("a bug in the provider"), ErrorCode.INTERNAL),
    ],
)
def test_a_provider_that_fails_while_taking_a_request_leaves_the_outcome_unknown(
    failure: Exception, code: ErrorCode
) -> None:
    async def scenario(b: Bench, provider: Tampered) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        provider.submit_error = failure

        returned = await b.move(OPERATOR, {"head.rothead": 1.0})
        provider.submit_error = None

        record = await assert_lost(b, returned.operation_id, code)
        assert returned.state is OperationState.OUTCOME_UNKNOWN
        assert steps(record) == [
            Step.REQUESTED,
            Step.VALIDATED,
            Step.DISPATCHED,
            Step.LOST_TRACK,
        ]

    run_tampered(scenario)


def test_a_request_abandoned_after_the_provider_took_it_is_still_followed() -> None:
    async def scenario(b: Bench, provider: Tampered) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        provider.reply_gate = asyncio.Event()

        submitting = asyncio.create_task(b.move(OPERATOR, {"head.rothead": 0.2}))
        await b.settle()
        submitting.cancel()  # the caller goes away before the provider's answer arrives
        with pytest.raises(asyncio.CancelledError):
            await submitting
        (abandoned,) = b.store.records()
        record = await b.finish(abandoned.operation_id)

        assert record.state is OperationState.COMPLETED
        assert record.events == tuple(await b.harness.provider.history(record.operation_id))
        assert math.isclose(await b.position("head.rothead"), 0.2)
        assert assembly(await b.supervisor.status(OPERATOR), "head").owner is None

    run_tampered(scenario)


def test_a_request_abandoned_before_the_provider_took_it_ends_unknown() -> None:
    async def scenario(b: Bench, provider: Tampered) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        provider.submit_gate = asyncio.Event()

        submitting = asyncio.create_task(b.move(OPERATOR, {"head.rothead": 0.2}))
        await b.settle()
        submitting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await submitting
        await b.settle()
        (abandoned,) = b.store.records()

        assert abandoned.state is OperationState.OUTCOME_UNKNOWN
        assert not await b.reached_provider(abandoned.operation_id)
        await assert_lost(b, abandoned.operation_id, ErrorCode.UNKNOWN_OPERATION)

    run_tampered(scenario)


# When the store cannot be written, nothing new is sent and nothing already seen is skipped.


def test_a_request_the_store_cannot_record_is_never_dispatched_and_holds_nothing() -> None:
    store = BrokenStore()

    async def scenario(b: Bench, provider: Tampered) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        before = await b.positions()

        store.refuse = lambda entry: isinstance(entry, Decision) and entry.step is Step.DISPATCHED
        with pytest.raises(OSError, match="no space left"):
            await b.move(OPERATOR, {"head.rothead": 0.4})
        sent = list(provider.calls)
        store.refuse = None
        await b.harness.advance(1.0)
        unmoved = await b.positions()
        head = assembly(await b.supervisor.status(OPERATOR), "head")
        after = await b.move(SECOND_OPERATOR, {"head.neck": 0.1})

        assert "submit" not in sent, "a request with no dispatch record reached the provider"
        assert unmoved == before, "an unrecorded request moved a joint"
        assert head.owner is None, "the unsent request still held head"
        assert after.state is OperationState.ACCEPTED, "another principal was kept out of head"

    run_tampered(scenario, store=store)


def test_an_event_the_store_refused_is_written_at_the_next_look() -> None:
    store = BrokenStore()

    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        accepted = await b.move(OPERATOR, {"head.rothead": 0.2})

        store.refuse = lambda entry: True
        await b.harness.advance(0.1)
        await b.settle()  # the supervisor tries to record the progress, and cannot
        while_broken = b.store.get(accepted.operation_id)
        store.refuse = None
        record = await b.finish(accepted.operation_id)

        assert while_broken is not None
        assert [event.state for event in while_broken.events] == [OperationState.ACCEPTED]
        assert record.state is OperationState.COMPLETED
        assert record.events == tuple(await b.harness.provider.history(record.operation_id))
        assert steps(record) == [Step.REQUESTED, Step.VALIDATED, Step.DISPATCHED]

    run(scenario, store=store)
