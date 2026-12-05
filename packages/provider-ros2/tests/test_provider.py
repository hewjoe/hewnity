"""Behaviour of the ROS 2 provider that the shared scenarios do not reach.

Most of it follows from running on a real controller: one goal per controller, a graph
that outlives the provider, and other ROS clients that can reach the same controller.
Every test here runs against the mock target.
"""

import asyncio

import pytest
from hewnity_contracts import (
    ArmState,
    ErrorCode,
    OperationEvent,
    OperationState,
    ProviderError,
    ValueKind,
    check_history,
)
from hewnity_provider_ros2 import Ros2Provider
from provider_ros2_support import (
    JOINTS,
    RawGraph,
    Ros2MockHarness,
    move,
    position,
    run,
    until_terminal,
)

SLOW = 0.25  # radians per second: four seconds from the middle of the head's range to its end


def test_a_busy_assembly_refuses_a_move_on_another_of_its_joints(harness: Ros2MockHarness) -> None:
    # The joint trajectory controller replaces its goal when it accepts a new one, so the
    # unit that is busy is the controller, which is the assembly.
    async def body(provider: Ros2Provider) -> None:
        await provider.arm("head")
        await provider.arm("leftArm")
        first = move({"head.rothead": 1.0}, max_speed=SLOW)
        await provider.submit(first)

        same_assembly = await provider.submit(move({"head.neck": 0.5}))
        other_assembly = await provider.submit(move({"leftArm.bicep": 0.2}))
        final = await until_terminal(provider, first.operation_id)

        assert same_assembly.state is OperationState.REJECTED
        assert same_assembly.error is ErrorCode.RESOURCE_BUSY
        assert other_assembly.state is OperationState.ACCEPTED
        assert final.state is OperationState.COMPLETED
        assert await position(provider, "head.neck") == 0.0

    run(harness, body)


def test_a_move_may_not_span_assemblies(harness: Ros2MockHarness) -> None:
    async def body(provider: Ros2Provider) -> None:
        await provider.arm("head")
        await provider.arm("leftArm")

        first = await provider.submit(move({"head.rothead": 0.5, "leftArm.bicep": 0.5}))
        await asyncio.sleep(0.5)

        assert first.state is OperationState.REJECTED
        assert first.error is ErrorCode.UNSUPPORTED
        assert await position(provider, "head.rothead") == 0.0
        assert await position(provider, "leftArm.bicep") == 0.0

    run(harness, body)


def test_watch_follows_an_operation_to_its_end(harness: Ros2MockHarness) -> None:
    async def body(provider: Ros2Provider) -> None:
        await provider.arm("head")
        request = move({"head.rothead": 0.6})  # 1.2 s at the default speed

        await provider.submit(request)
        watched: list[OperationEvent] = [e async for e in provider.watch(request.operation_id)]

        states = [event.state for event in watched]
        assert tuple(watched) == await provider.history(request.operation_id)
        check_history(states)
        assert states[0] is OperationState.ACCEPTED
        assert states[-1] is OperationState.COMPLETED
        assert states.count(OperationState.RUNNING) >= 2, "no progress was reported"
        progress = [e for e in watched if e.state is OperationState.RUNNING]
        assert all(len(e.observations) == 1 for e in progress)
        assert all(o.kind is ValueKind.SIMULATED for e in watched for o in e.observations)
        assert all(e.session_id == watched[0].session_id for e in watched)

    run(harness, body)


def test_a_restarted_provider_disarms_what_the_old_one_left_moving(
    harness: Ros2MockHarness,
) -> None:
    # The graph outlives the provider process. A new provider must not inherit an armed
    # assembly or a move in flight (ground rule 1).
    async def body(old: Ros2Provider) -> None:
        await old.arm("head")
        request = move({"head.rothead": 1.0}, max_speed=SLOW)
        await old.submit(request)
        await asyncio.sleep(1.0)

        new = harness.new_provider()
        await new.start()
        try:
            status = await new.status()
            held = await position(new, "head.rothead")
            await asyncio.sleep(1.0)
            refused = await new.submit(move({"head.rothead": 1.0}))
            abandoned = await until_terminal(old, request.operation_id)

            assert all(a.arm_state is ArmState.DISARMED for a in status.assemblies)
            assert 0.0 < held < 1.0, "the move was not stopped midway"
            assert await position(new, "head.rothead") == held, "the old move went on"
            assert refused.error is ErrorCode.NOT_ARMED
            assert status.session_id != (await old.status()).session_id
            # The old provider did not disarm, so all it knows is that its goal was aborted.
            assert abandoned.state is OperationState.FAILED
            assert abandoned.error is ErrorCode.INTERNAL
        finally:
            await new.stop()

    run(harness, body)


def test_stop_leaves_the_graph_disarmed(harness: Ros2MockHarness, raw: RawGraph) -> None:
    async def body(provider: Ros2Provider) -> None:
        await provider.arm("head")
        request = move({"head.rothead": 1.0}, max_speed=SLOW)
        await provider.submit(request)
        await asyncio.sleep(0.5)

        await provider.stop()

        final = (await provider.history(request.operation_id))[-1]
        assert final.state is OperationState.FAILED
        assert final.error is ErrorCode.NOT_ARMED
        assert not (await provider.status()).connected
        assert await asyncio.to_thread(raw.hardware) == {"head": "inactive", "leftArm": "inactive"}
        controllers = await asyncio.to_thread(raw.controllers)
        assert controllers["head_trajectory_controller"] == ("inactive", [])
        held = await asyncio.to_thread(raw.position, "head.rothead")
        await asyncio.sleep(0.5)
        assert await asyncio.to_thread(raw.position, "head.rothead") == held

    run(harness, body)


def test_a_goal_from_another_client_is_a_writer_too(
    harness: Ros2MockHarness, raw: RawGraph
) -> None:
    # A ROS tool can send a goal straight to the controller, past the provider
    # (HEW-ADR-0003, consequences). The provider cannot prevent it. It can refuse to add
    # a second writer, and it can say truthfully why its own operation ended.
    async def body(provider: Ros2Provider) -> None:
        await provider.arm("head")
        ours = move({"head.rothead": 1.0}, max_speed=SLOW)
        await provider.submit(ours)
        await asyncio.sleep(0.5)

        foreign = await asyncio.to_thread(raw.send_goal, "head", {"head.rothead": -0.5}, 2.0)
        preempted = await until_terminal(provider, ours.operation_id)
        refused = await provider.submit(move({"head.neck": 0.3}))
        outcome = await asyncio.to_thread(raw.result, foreign)
        await asyncio.sleep(0.2)
        afterwards = await provider.submit(move({"head.neck": 0.3}))

        assert foreign.accepted, "the controller refused the outside goal"
        assert preempted.state is OperationState.FAILED
        assert preempted.error is ErrorCode.RESOURCE_BUSY
        assert "did not issue" in preempted.message
        assert refused.state is OperationState.REJECTED
        assert refused.error is ErrorCode.RESOURCE_BUSY
        assert outcome[0] == 4, "the outside goal did not succeed"
        assert afterwards.state is OperationState.ACCEPTED

    run(harness, body)


def test_a_half_armed_assembly_is_not_reported_disarmed(
    harness: Ros2MockHarness, raw: RawGraph
) -> None:
    # Someone activates the hardware component behind the provider's back.
    async def body(provider: Ros2Provider) -> None:
        assert await asyncio.to_thread(lambda: raw.set_hardware("head", active=True)) == (
            True,
            "active",
        )

        status = {a.name: a.arm_state for a in (await provider.status()).assemblies}
        refused = await provider.submit(move({"head.rothead": 0.5}))
        await provider.disarm("head")
        after = {a.name: a.arm_state for a in (await provider.status()).assemblies}

        assert status == {"head": ArmState.ARMED, "leftArm": ArmState.DISARMED}
        assert refused.error is ErrorCode.NOT_ARMED
        assert "not fully armed" in refused.message
        assert after == {"head": ArmState.DISARMED, "leftArm": ArmState.DISARMED}

    run(harness, body)


def test_start_refuses_a_controller_that_commands_other_joints(
    harness: Ros2MockHarness,
) -> None:
    # The graph's head controller commands two joints; this provider is told of one.
    async def body() -> None:
        harness.launch()
        provider = harness.new_provider(joints=(JOINTS[0], JOINTS[2]))

        with pytest.raises(ProviderError) as raised:
            await provider.start()

        assert raised.value.code is ErrorCode.PROVIDER_UNAVAILABLE
        assert "head.neck/position" in raised.value.message
        assert not (await provider.status()).connected

    asyncio.run(body())


def test_arming_and_disarming_an_unknown_assembly_is_an_error(harness: Ros2MockHarness) -> None:
    async def body(provider: Ros2Provider) -> None:
        for call in (provider.arm, provider.disarm):
            with pytest.raises(ProviderError) as raised:
                await call("tail")
            assert raised.value.code is ErrorCode.UNKNOWN_TARGET

    run(harness, body)
