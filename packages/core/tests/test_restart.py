"""What a supervisor writes to a file, and what the next supervisor makes of it."""

import json
from datetime import timedelta
from pathlib import Path
from uuid import UUID

from hewnity_contracts import ArmState, ErrorCode, OperationState
from hewnity_core import FILE_FORMAT, EventSource, JsonlStore, OperationStore, Step

from .support import (
    AGENT,
    OPERATOR,
    Bench,
    Tampered,
    decision,
    last_reported,
    run,
    run_tampered,
    steps,
)


async def a_busy_session(b: Bench) -> None:
    """Leave one finished, one refused, one cancelled, and two unfinished operations."""
    await b.supervisor.arm(OPERATOR, "head")
    await b.supervisor.arm(OPERATOR, "leftArm")
    await b.supervisor.grant(
        OPERATOR,
        grantee=AGENT.principal,
        assemblies=["leftArm"],
        max_speed=0.5,
        valid_for=timedelta(minutes=5),
    )
    await b.finish((await b.move(OPERATOR, {"head.rothead": 0.2}, task="finished")).operation_id)
    await b.move(AGENT, {"head.rothead": 0.4}, task="refused")
    cancelled = await b.move(OPERATOR, {"head.rothead": 1.0}, max_speed=0.1, task="cancelled")
    await b.harness.advance(0.5)
    await b.supervisor.cancel(OPERATOR, cancelled.operation_id)
    await b.finish(cancelled.operation_id)
    await b.move(OPERATOR, {"head.neck": 1.0}, max_speed=0.1, task="running")
    await b.harness.advance(1.0)
    await b.move(AGENT, {"leftArm.bicep": 1.0}, max_speed=0.1, task="accepted")
    await b.settle()


def by_task(store: OperationStore) -> dict[str, UUID]:
    return {record.request.task: record.operation_id for record in store.records()}


def test_a_jsonl_store_reads_back_exactly_what_was_written(tmp_path: Path) -> None:
    path = tmp_path / "operations.jsonl"

    with JsonlStore(path) as written:
        run(a_busy_session, store=written)
        before = written.records()
    with JsonlStore(path) as reopened:
        after = reopened.records()

        assert reopened.skipped_lines == 0
    assert len(before) == 5
    assert after == before


def test_the_file_is_json_lines_under_a_format_header(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "operations.jsonl"

    with JsonlStore(path) as store:
        run(a_busy_session, store=store)

    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert lines[0] == {"kind": "header", "format": FILE_FORMAT}
    assert {line["kind"] for line in lines[1:]} == {"begin", "entry"}
    assert sum(line["kind"] == "begin" for line in lines) == 5


def test_an_operation_unfinished_at_a_stop_reads_back_as_outcome_unknown_and_is_not_resumed(
    tmp_path: Path,
) -> None:
    """A simulated stop: the process ends mid-move, and a new one opens the same file."""
    path = tmp_path / "operations.jsonl"
    left: dict[str, bytes] = {}
    tasks: dict[str, UUID] = {}

    async def until_the_stop(b: Bench) -> None:
        await a_busy_session(b)
        left["file"] = path.read_bytes()  # what a process that died here leaves behind
        tasks.update(by_task(b.store))

    async def after_the_restart(b: Bench) -> None:
        before = await b.positions()
        status = await b.supervisor.status(OPERATOR)

        for task, last_state in (("running", "running"), ("accepted", "accepted")):
            record = await b.supervisor.record(OPERATOR, tasks[task])
            reported = last_reported(record)
            assert reported.event.state is OperationState.OUTCOME_UNKNOWN
            assert reported.event.at == b.harness.now(), "the time the new process found it"
            assert reported.event.at > record.events[-2].at
            assert reported.source is EventSource.SUPERVISOR
            assert steps(record)[-1] is Step.LOST_TRACK
            assert decision(record, Step.LOST_TRACK).principal == "system:supervisor"
            assert f"(last recorded state: {last_state})" in reported.event.message
            assert record.events[-2].state.value == last_state, "earlier events were lost"
            assert not await b.reached_provider(tasks[task]), "an unfinished move was resent"
        await b.harness.advance(30.0)
        assert await b.positions() == before, "an unfinished move was resumed"
        assert all(a.arm_state is ArmState.DISARMED for a in status.assemblies)
        assert all(a.armed_by is None and a.owner is None for a in status.assemblies)
        assert status.grants == ()

        finished = await b.supervisor.record(OPERATOR, tasks["finished"])
        refused = await b.supervisor.record(OPERATOR, tasks["refused"])
        cancelled = await b.supervisor.record(OPERATOR, tasks["cancelled"])
        assert finished.state is OperationState.COMPLETED
        assert refused.last_event is not None
        assert refused.last_event.error is ErrorCode.UNAUTHORIZED
        assert cancelled.state is OperationState.CANCELLED
        for record in (finished, refused, cancelled):
            assert Step.LOST_TRACK not in steps(record)

    async def after_a_second_restart(b: Bench) -> None:
        await b.supervisor.status(OPERATOR)

    with JsonlStore(path) as first:
        run(until_the_stop, store=first)
    path.write_bytes(left["file"])
    with JsonlStore(path) as second:
        assert {r.state for r in second.records()} >= {
            OperationState.RUNNING,
            OperationState.ACCEPTED,
        }, "the store itself only reads back what was written"
        run(after_the_restart, store=second, hours_later=1)
        once = second.records()
    with JsonlStore(path) as third:
        run(after_a_second_restart, store=third, hours_later=2)

        assert third.records() == once, "the same stop was reported twice"
    assert path.read_bytes().startswith(left["file"]), "the file was rewritten, not appended to"


def test_a_new_supervisor_sends_the_provider_nothing_on_its_own(tmp_path: Path) -> None:
    path = tmp_path / "operations.jsonl"
    with JsonlStore(path) as first:
        run(a_busy_session, store=first)

    async def scenario(b: Bench, provider: Tampered) -> None:
        await b.settle()

        lost = [r for r in b.store.records() if Step.LOST_TRACK in steps(r)]
        assert len(lost) == 2, "the two unfinished operations were found and closed"
        assert provider.calls == [], "starting up touched the provider"

    with JsonlStore(path) as second:
        run_tampered(scenario, store=second)
