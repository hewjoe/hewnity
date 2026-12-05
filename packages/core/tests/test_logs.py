"""Logs: every line about an operation carries its IDs, and no line carries free text."""

import logging
from datetime import timedelta
from uuid import UUID

import pytest
from hewnity_contracts import ErrorCode
from hewnity_core import InvalidRequest, OperationRecord, SupervisorError

from .support import AGENT, OPERATOR, SECOND_AGENT, Bench, run

# Synthetic words a person might have said. None of it may reach a log.
TASK = "Ada asked the robot to look at the kitchen door"
ODD_TARGET = 0.4321


_STANDARD = frozenset(logging.makeLogRecord({}).__dict__)


def text_of(record: logging.LogRecord) -> str:
    """The message and every field the supervisor attached to one record.

    The standard fields are left out: a timestamp or a thread ID is not something a
    caller wrote, and a number in one could look like an argument by chance.
    """
    attached = {name: value for name, value in record.__dict__.items() if name not in _STANDARD}
    return f"{record.getMessage()} {attached}"


async def a_mixed_session(b: Bench) -> dict[UUID, OperationRecord]:
    """One completed move under a grant, one refusal, one provider refusal, one cancel."""
    await b.supervisor.arm(OPERATOR, "head")
    await b.supervisor.grant(
        OPERATOR,
        grantee=AGENT.principal,
        assemblies=["head"],
        max_speed=0.5,
        valid_for=timedelta(minutes=1),
    )
    completed = await b.finish(
        (await b.move(AGENT, {"head.rothead": ODD_TARGET}, task=TASK)).operation_id
    )
    refused = await b.move(SECOND_AGENT, {"head.rothead": ODD_TARGET}, task=TASK)
    out_of_range = await b.move(OPERATOR, {"head.rothead": 5.4321}, task=TASK)
    cancelled = await b.move(OPERATOR, {"head.neck": 1.0}, max_speed=0.1, task=TASK)
    await b.harness.advance(0.5)
    with pytest.raises(SupervisorError):
        await b.supervisor.cancel(AGENT, cancelled.operation_id)
    await b.supervisor.cancel(OPERATOR, cancelled.operation_id)
    cancelled = await b.finish(cancelled.operation_id)
    return {r.operation_id: r for r in (completed, refused, out_of_range, cancelled)}


def test_every_line_about_an_operation_carries_its_operation_and_trace_ids(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, logger="hewnity_core")
    session: dict[UUID, OperationRecord] = {}

    async def scenario(b: Bench) -> None:
        session.update(await a_mixed_session(b))
        for operation_id in session:
            await b.supervisor.record(OPERATOR, operation_id)

    run(scenario)

    traces: dict[str, str] = {}
    for operation_id, record in session.items():
        assert record.trace_id is not None
        traces[str(operation_id)] = record.trace_id
    said: dict[str, set[str]] = {operation_id: set() for operation_id in traces}
    for line in caplog.records:
        operation_id = getattr(line, "operation_id", None)
        mentioned = [known for known in traces if known in line.getMessage()]
        if operation_id is None:
            assert not mentioned, f"a line names an operation without carrying its ID: {line.msg}"
            continue
        assert operation_id in traces
        assert getattr(line, "trace_id", None) == traces[operation_id]
        assert mentioned == [operation_id]
        assert traces[operation_id] in line.getMessage()
        said[operation_id].add(line.getMessage().split(" ", 1)[0])
    for operation_id, words in said.items():
        assert {"requested", "state"} <= words, f"{operation_id} was not logged from the start"
    assert {"validated", "dispatched", "refused", "cancel", "cancel_refused"} <= set().union(
        *said.values()
    )


def test_no_log_line_carries_task_text_arguments_or_a_provider_message(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, logger="hewnity_core")

    async def scenario(b: Bench) -> None:
        await a_mixed_session(b)
        await b.supervisor.status(OPERATOR)

    run(scenario)

    assert len(caplog.records) > 20
    for line in caplog.records:
        text = text_of(line)
        assert "Ada" not in text and "kitchen" not in text, "task text reached a log"
        assert ".4321" not in text, "an argument reached a log"
        assert "allows" not in text and "asked for" not in text, "a provider message was logged"


def test_calls_that_are_not_operations_are_logged_with_who_asked(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="hewnity_core")

    async def scenario(b: Bench) -> None:
        with pytest.raises(SupervisorError) as raised:
            await b.supervisor.arm(AGENT, "head")
        assert raised.value.code is ErrorCode.UNAUTHORIZED
        with pytest.raises(SupervisorError):
            await b.supervisor.grant(
                AGENT,
                grantee=AGENT.principal,
                assemblies=["head"],
                max_speed=9.0,
                valid_for=timedelta(days=1),
            )
        await b.supervisor.arm(OPERATOR, "head")
        await b.supervisor.disarm(OPERATOR, "head")

    run(scenario)

    lines = [line.getMessage() for line in caplog.records]
    assert lines == [
        "arm refused error=unauthorized principal=agent:conversation surface=mcp assembly=head",
        "grant refused error=unauthorized principal=agent:conversation surface=mcp"
        " grantee=agent:conversation",
        "armed assembly=head principal=operator:joe surface=cli",
        "arming ended assembly=head principal=system:supervisor",
        "disarmed assembly=head principal=operator:joe surface=cli",
    ]
    assert caplog.records[0].levelno == logging.WARNING
    assert getattr(caplog.records[0], "principal", None) == "agent:conversation"


def test_free_text_from_a_caller_never_reaches_a_log(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="hewnity_core")
    planted = "x\nFORGED LINE operator:joe armed everything"

    async def scenario(b: Bench) -> None:
        good = {"targets": {"head.rothead": 0.1}}
        with pytest.raises(InvalidRequest):
            await b.supervisor.arm(AGENT, planted)
        with pytest.raises(InvalidRequest):
            await b.supervisor.disarm(AGENT, planted)
        with pytest.raises(InvalidRequest):
            await b.supervisor.revoke(AGENT, planted)
        with pytest.raises(InvalidRequest):
            await b.supervisor.grant(
                AGENT,
                grantee=planted,
                assemblies=[planted],
                max_speed=1.0,
                valid_for=timedelta(minutes=1),
            )
        with pytest.raises(InvalidRequest):
            await b.supervisor.submit(AGENT, planted, good)
        with pytest.raises(InvalidRequest):
            await b.supervisor.submit(AGENT, "joint.move", good, trace_id=planted)
        with pytest.raises(InvalidRequest):
            await b.supervisor.submit(AGENT, "joint.move", {"targets": {planted: 0.1}})

    run(scenario)

    assert len(caplog.records) == 7
    for line in caplog.records:
        assert "FORGED" not in text_of(line)
        assert line.getMessage() == "request invalid principal=agent:conversation surface=mcp"
