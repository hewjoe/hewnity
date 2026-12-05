"""The record is enough to print the `hewnity why` timeline of interface sketch 2."""

from datetime import timedelta
from pathlib import Path
from uuid import UUID

import pytest
from hewnity_contracts import OperationState, deg_to_rad
from hewnity_core import JsonlStore, SupervisorError, format_timeline, timeline

from .support import AGENT, OPERATOR, Bench, run

# 09:14:02.110, the moment the sketch's operation 9d02 is requested.
SKETCH_START = 9 * 3600 + 14 * 60 + 2.110


def test_the_record_reproduces_the_sketch_timeline() -> None:
    """The sketch's session: move head.neck to -30 degrees at 5 degrees a second, then cancel.

    Same steps, same order, same times for the cancel. Two differences are the fake's:
    the manual clock does not move inside one call, so the first three lines share a
    time, and the provider is `fake`. One is this slice's: "profile" and "limits ok" are
    not checked here, because profiles are a later slice and the provider checks limits.
    """
    ids = iter(
        [
            UUID("9d02c5a8-6f0e-4b7c-9a51-3e2d7c1b8f40"),  # the operation
            UUID("5b1f0c2e-8a3d-4e6f-b7a9-0c1d2e3f4a5b"),  # its trace
        ]
    )

    async def scenario(b: Bench) -> None:
        b.harness.clock.advance(SKETCH_START)
        await b.supervisor.arm(OPERATOR, "head")

        moving = await b.supervisor.submit(
            OPERATOR,
            "joint.move",
            {"targets": {"head.neck": deg_to_rad(-30)}, "max_speed": deg_to_rad(5)},
        )
        await b.harness.advance(2.3)
        b.harness.clock.advance(0.021)
        await b.supervisor.cancel(OPERATOR, moving.operation_id)
        await b.harness.advance(0.016)
        record = await b.supervisor.record(OPERATOR, moving.operation_id)

        assert format_timeline(record).splitlines() == [
            "09:14:02.110  requested   operator:joe via cli · joint.move head.neck -30° at 5°/s",
            "09:14:02.110  validated   operator:joe is an operator · head armed by operator:joe"
            " · head owned by operator:joe",
            "09:14:02.110  dispatched  fake@0.1.0 · goal 9d02…",
            "09:14:04.431  cancel      requested by operator:joe via cli",
            "09:14:04.447  cancelled   motion stopped on request"
            " · final head.neck -11.5° (simulated)",
        ]

    run(scenario, new_id=lambda: next(ids))


def test_a_refusal_reads_plainly() -> None:
    async def scenario(b: Bench) -> None:
        refused = await b.move(AGENT, {"head.rothead": deg_to_rad(20)})

        assert [f"{line.label}: {line.detail}" for line in timeline(refused)] == [
            "requested: agent:conversation via mcp · joint.move head.rothead 20°",
            "refused: agent:conversation holds no grant",
            "rejected: unauthorized · agent:conversation holds no grant",
        ]

    run(scenario)


def test_a_grant_and_a_refused_cancel_show_in_the_timeline() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        grant = await b.supervisor.grant(
            OPERATOR,
            grantee=AGENT.principal,
            assemblies=["head"],
            max_speed=0.5,
            valid_for=timedelta(minutes=10),
        )
        moving = await b.move(OPERATOR, {"head.neck": 0.5})
        with pytest.raises(SupervisorError):
            await b.supervisor.cancel(AGENT, moving.operation_id)
        granted = await b.move(AGENT, {"leftArm.bicep": 0.1})
        operators = await b.finish(moving.operation_id)

        details = {line.label: line.detail for line in timeline(operators)}
        assert details["cancel"] == (
            "refused for agent:conversation via mcp · agent:conversation may cancel only"
            " its own operations; this one is operator:joe's"
        )
        assert details["completed"] == "final head.neck 28.6° (simulated)"
        assert timeline(granted)[1].detail == (
            "the grant from operator:joe covers head, not leftArm"
        )
        assert grant.granted_by == "operator:joe"

    run(scenario)


def test_every_event_can_be_shown() -> None:
    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        moving = await b.move(OPERATOR, {"head.rothead": 0.1})
        await b.harness.advance(0.1)
        await b.supervisor.cancel(OPERATOR, moving.operation_id)
        record = await b.finish(moving.operation_id)

        labels = [line.label for line in timeline(record, every_event=True)]
        assert labels == [
            "requested",
            "validated",
            "dispatched",
            "accepted",
            "running",
            "running",
            "cancel",
            "cancelling",
            "cancelled",
        ]
        assert record.state is OperationState.CANCELLED
        assert len(timeline(record)) == 5

    run(scenario)


def test_a_record_read_back_from_a_file_prints_the_same_timeline(tmp_path: Path) -> None:
    path = tmp_path / "operations.jsonl"
    printed: list[str] = []

    async def scenario(b: Bench) -> None:
        await b.supervisor.arm(OPERATOR, "head")
        moving = await b.move(OPERATOR, {"head.rothead": 0.1})
        await b.harness.advance(0.1)
        await b.supervisor.cancel(OPERATOR, moving.operation_id)
        record = await b.finish(moving.operation_id)
        printed.append(format_timeline(record, every_event=True))

    with JsonlStore(path) as written:
        run(scenario, store=written)
    with JsonlStore(path) as reopened:
        (record,) = reopened.records()

    assert format_timeline(record, every_event=True) == printed[0]
    assert len(printed[0].splitlines()) == 9
