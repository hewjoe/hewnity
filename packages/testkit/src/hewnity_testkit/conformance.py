"""The scenarios every provider must pass, whatever it is built on.

Use it from a provider's tests by subclassing and supplying a harness:

    class TestMyProvider(ProviderConformance):
        @pytest.fixture
        def harness_factory(self) -> Callable[[], ProviderHarness]:
            return MyHarness

Scenarios that need fault injection skip when the harness cannot provide it.
A pass against the fake provider establishes contract behaviour only.
"""

import asyncio
import math
from collections.abc import Awaitable, Callable
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from hewnity_contracts import (
    VIRTUAL_TARGETS,
    ArmState,
    ErrorCode,
    JointMoveArgs,
    JointMoveRequest,
    NavigateToArgs,
    NavigateToRequest,
    OperationEvent,
    OperationState,
    ProviderError,
    Unit,
    ValueKind,
    assembly_of,
    check_history,
)

from .harness import HarnessJoint, ProviderHarness

Scenario = Callable[[ProviderHarness], Awaitable[None]]
HarnessFactory = Callable[[], ProviderHarness]

_STEP = 0.05
_TIMEOUT = 60.0
_CLOSE = 1e-6
_PRINCIPAL = "operator:conformance"


def _why(event: OperationEvent) -> str:
    code = event.error.value if event.error else "no code"
    return f"got '{event.state.value}' ({code}): {event.message}"


def _same(a: float, b: float) -> bool:
    return math.isclose(a, b, abs_tol=_CLOSE)


async def _position(h: ProviderHarness, joint: str) -> float:
    for observation in await h.provider.observe():
        if observation.name == f"{joint}.position":
            assert observation.value is not None, f"{joint} has no known position"
            return observation.value
    raise AssertionError(f"the provider reports no position for {joint}")


async def _positions(h: ProviderHarness) -> dict[str, float]:
    return {joint.name: await _position(h, joint.name) for joint in h.joints}


def _unchanged(before: dict[str, float], after: dict[str, float]) -> bool:
    return all(_same(before[name], after[name]) for name in before)


def _far_end(joint: HarnessJoint, position: float) -> float:
    return joint.upper if joint.upper - position >= position - joint.lower else joint.lower


def _move(
    h: ProviderHarness,
    targets: dict[str, float],
    *,
    max_speed: float | None = None,
    robot_id: str | None = None,
) -> JointMoveRequest:
    return JointMoveRequest(
        robot_id=robot_id or h.provider.info.robot_id,
        principal=_PRINCIPAL,
        issued_at=h.now(),
        args=JointMoveArgs(targets=targets, max_speed=max_speed),
    )


async def _latest(h: ProviderHarness, operation_id: UUID) -> OperationEvent:
    return (await h.provider.history(operation_id))[-1]


async def _until_terminal(h: ProviderHarness, operation_id: UUID) -> OperationEvent:
    waited = 0.0
    while True:
        event = await _latest(h, operation_id)
        if event.terminal:
            return event
        assert waited < _TIMEOUT, f"still '{event.state.value}' after {_TIMEOUT} s"
        await h.advance(_STEP)
        waited += _STEP


async def _arm_all(h: ProviderHarness) -> None:
    for assembly in (await h.provider.status()).assemblies:
        await h.provider.arm(assembly.name)


async def _start_slow_move(
    h: ProviderHarness, joint: HarnessJoint
) -> tuple[JointMoveRequest, float, float]:
    """Submit a move that takes about four seconds. Return it with its start and target."""
    start = await _position(h, joint.name)
    target = _far_end(joint, start)
    request = _move(h, {joint.name: target}, max_speed=abs(target - start) / 4.0)
    first = await h.provider.submit(request)
    assert first.state is OperationState.ACCEPTED, _why(first)
    return request, start, target


# Startup and arming


async def starts_disarmed_and_still(h: ProviderHarness) -> None:
    status = await h.provider.status()
    assert status.connected
    assert status.session_id
    assert status.assemblies, "a provider reports at least one assembly"
    assert all(a.arm_state is ArmState.DISARMED for a in status.assemblies), "not disarmed"

    before = await _positions(h)
    await h.advance(1.0)

    assert _unchanged(before, await _positions(h)), "something moved at startup"


async def refuses_motion_while_disarmed(h: ProviderHarness) -> None:
    joint = h.joints[0]
    before = await _positions(h)

    first = await h.provider.submit(_move(h, {joint.name: _far_end(joint, before[joint.name])}))
    await h.advance(1.0)

    assert first.state is OperationState.REJECTED, _why(first)
    assert first.error is ErrorCode.NOT_ARMED
    assert _unchanged(before, await _positions(h)), "a refused move still moved"


async def arming_is_per_assembly(h: ProviderHarness) -> None:
    assemblies = [a.name for a in (await h.provider.status()).assemblies]
    if len(assemblies) < 2:
        pytest.skip("the harness has only one assembly")
    armed, other = assemblies[0], assemblies[1]
    joint = next(j for j in h.joints if assembly_of(j.name) == other)
    await h.provider.arm(armed)

    first = await h.provider.submit(_move(h, {joint.name: joint.upper}))

    assert first.state is OperationState.REJECTED, _why(first)
    assert first.error is ErrorCode.NOT_ARMED


async def disarming_stops_motion(h: ProviderHarness) -> None:
    joint = h.joints[0]
    await _arm_all(h)
    request, start, target = await _start_slow_move(h, joint)
    await h.advance(1.0)

    await h.provider.disarm(assembly_of(joint.name))
    final = await _until_terminal(h, request.operation_id)
    held = await _position(h, joint.name)
    await h.advance(1.0)

    assert final.state is OperationState.FAILED, _why(final)
    assert final.error is ErrorCode.NOT_ARMED
    assert not _same(held, start), "the joint never moved"
    assert not _same(held, target), "the joint finished the move"
    assert _same(held, await _position(h, joint.name)), "the joint kept moving after disarm"
    again = await h.provider.submit(_move(h, {joint.name: target}))
    assert again.error is ErrorCode.NOT_ARMED, _why(again)


# The normal path


async def completes_a_move_with_evidence(h: ProviderHarness) -> None:
    joint = h.joints[0]
    await _arm_all(h)
    target = _far_end(joint, await _position(h, joint.name))
    request = _move(h, {joint.name: target})

    first = await h.provider.submit(request)
    final = await _until_terminal(h, request.operation_id)
    history = await h.provider.history(request.operation_id)

    assert first.state is OperationState.ACCEPTED, _why(first)
    assert final.state is OperationState.COMPLETED, _why(final)
    check_history(event.state for event in history)
    assert all(event.operation_id == request.operation_id for event in history)
    assert [event.at for event in history] == sorted(event.at for event in history)
    assert final.evidence is h.provider.info.position_evidence
    if h.provider.info.target in VIRTUAL_TARGETS:
        assert final.evidence is ValueKind.SIMULATED, "a virtual target claimed real evidence"
    assert _same(await _position(h, joint.name), target)


async def moves_several_joints_in_one_operation(h: ProviderHarness) -> None:
    first_joint, second_joint = h.joints[0], h.joints[1]
    await _arm_all(h)
    targets = {first_joint.name: first_joint.upper, second_joint.name: second_joint.lower}
    request = _move(h, targets)

    await h.provider.submit(request)
    final = await _until_terminal(h, request.operation_id)

    assert final.state is OperationState.COMPLETED, _why(final)
    for name, target in targets.items():
        assert _same(await _position(h, name), target)


async def observations_say_what_they_are(h: ProviderHarness) -> None:
    info = h.provider.info
    observations = {o.name: o for o in await h.provider.observe()}

    for joint in h.joints:
        observation = observations.get(f"{joint.name}.position")
        assert observation is not None, f"no position reported for {joint.name}"
        assert observation.unit is Unit.RADIAN
        assert observation.source == info.id
        assert observation.kind is not ValueKind.UNKNOWN
        assert abs(observation.age(h.now())) < timedelta(seconds=5)
        if info.target in VIRTUAL_TARGETS:
            assert observation.kind is ValueKind.SIMULATED, "a virtual value posed as real"


# Refusals


async def refuses_a_target_outside_the_limits(h: ProviderHarness) -> None:
    joint = h.joints[0]
    await _arm_all(h)
    before = await _positions(h)

    first = await h.provider.submit(_move(h, {joint.name: joint.upper + 0.5}))
    await h.advance(1.0)

    assert first.state is OperationState.REJECTED, _why(first)
    assert first.error is ErrorCode.OUT_OF_RANGE
    assert _unchanged(before, await _positions(h))


async def refuses_an_unknown_joint(h: ProviderHarness) -> None:
    await _arm_all(h)

    first = await h.provider.submit(_move(h, {"nowhere.nothing": 0.0}))

    assert first.state is OperationState.REJECTED, _why(first)
    assert first.error is ErrorCode.UNKNOWN_TARGET


async def refuses_a_request_for_another_robot(h: ProviderHarness) -> None:
    joint = h.joints[0]
    await _arm_all(h)
    before = await _positions(h)

    first = await h.provider.submit(_move(h, {joint.name: joint.upper}, robot_id="another-robot"))
    await h.advance(1.0)

    assert first.state is OperationState.REJECTED, _why(first)
    assert first.error is ErrorCode.WRONG_ROBOT
    assert _unchanged(before, await _positions(h))


async def refuses_a_capability_it_does_not_offer(h: ProviderHarness) -> None:
    if "navigation.go_to" in h.provider.info.capabilities:
        pytest.skip("this provider offers navigation.go_to")
    request = NavigateToRequest(
        robot_id=h.provider.info.robot_id,
        principal=_PRINCIPAL,
        issued_at=h.now(),
        args=NavigateToArgs(x=1.0, y=0.0, yaw=0.0),
    )

    first = await h.provider.submit(request)

    assert first.state is OperationState.REJECTED, _why(first)
    assert first.error is ErrorCode.UNSUPPORTED


async def an_expired_request_never_moves(h: ProviderHarness) -> None:
    joint = h.joints[0]
    await _arm_all(h)
    before = await _positions(h)
    request = JointMoveRequest(
        robot_id=h.provider.info.robot_id,
        principal=_PRINCIPAL,
        issued_at=h.now() - timedelta(seconds=10),
        valid_until=h.now() - timedelta(seconds=5),
        args=JointMoveArgs(targets={joint.name: _far_end(joint, before[joint.name])}),
    )

    first = await h.provider.submit(request)
    await h.advance(1.0)

    assert first.state is OperationState.EXPIRED, _why(first)
    assert _unchanged(before, await _positions(h)), "an expired request moved a joint"


# Ownership and duplicates


async def resubmitting_does_not_execute_twice(h: ProviderHarness) -> None:
    joint = h.joints[0]
    await _arm_all(h)
    request = _move(h, {joint.name: _far_end(joint, await _position(h, joint.name))})

    await h.provider.submit(request)
    during = await h.provider.submit(request)
    final = await _until_terminal(h, request.operation_id)
    history = await h.provider.history(request.operation_id)
    after = await h.provider.submit(request)
    await h.advance(1.0)

    assert during.operation_id == request.operation_id
    assert during.state is not OperationState.REJECTED, _why(during)
    assert final.state is OperationState.COMPLETED, _why(final)
    assert after == final, "resubmitting a finished operation changed its outcome"
    assert await h.provider.history(request.operation_id) == history
    assert [e.state for e in history].count(OperationState.ACCEPTED) == 1


async def refuses_a_second_writer(h: ProviderHarness) -> None:
    joint = h.joints[0]
    await _arm_all(h)
    request, start, target = await _start_slow_move(h, joint)
    await h.advance(0.2)

    second = await h.provider.submit(_move(h, {joint.name: start}))
    final = await _until_terminal(h, request.operation_id)

    assert second.state is OperationState.REJECTED, _why(second)
    assert second.error is ErrorCode.RESOURCE_BUSY
    assert final.state is OperationState.COMPLETED, _why(final)
    assert _same(await _position(h, joint.name), target), "the second request changed the move"


# Cancellation


async def cancelling_before_execution_prevents_the_move(h: ProviderHarness) -> None:
    joint = h.joints[0]
    await _arm_all(h)
    request, start, target = await _start_slow_move(h, joint)

    await h.provider.cancel(request.operation_id)
    final = await _until_terminal(h, request.operation_id)
    position = await _position(h, joint.name)

    assert final.state is OperationState.CANCELLED, _why(final)
    assert abs(position - start) < abs(target - start) / 2, "the joint went most of the way"


async def cancelling_during_execution_stops_the_joint(h: ProviderHarness) -> None:
    joint = h.joints[0]
    await _arm_all(h)
    request, start, target = await _start_slow_move(h, joint)
    await h.advance(1.0)

    await h.provider.cancel(request.operation_id)
    final = await _until_terminal(h, request.operation_id)
    states = [event.state for event in await h.provider.history(request.operation_id)]
    held = await _position(h, joint.name)
    await h.advance(1.0)

    assert final.state is OperationState.CANCELLED, _why(final)
    assert OperationState.CANCELLING in states, "a cancel request is not a confirmed cancel"
    check_history(states)
    assert not _same(held, start), "the joint never moved"
    assert not _same(held, target), "the joint finished the move"
    assert _same(held, await _position(h, joint.name)), "the joint kept moving after cancel"


async def cancelling_after_completion_changes_nothing(h: ProviderHarness) -> None:
    joint = h.joints[0]
    await _arm_all(h)
    request = _move(h, {joint.name: _far_end(joint, await _position(h, joint.name))})
    await h.provider.submit(request)
    final = await _until_terminal(h, request.operation_id)
    history = await h.provider.history(request.operation_id)

    await h.provider.cancel(request.operation_id)
    await h.advance(0.5)

    assert final.state is OperationState.COMPLETED, _why(final)
    assert await h.provider.history(request.operation_id) == history


async def cancelling_an_unknown_operation_is_an_error(h: ProviderHarness) -> None:
    with pytest.raises(ProviderError) as raised:
        await h.provider.cancel(uuid4())

    assert raised.value.code is ErrorCode.UNKNOWN_OPERATION


# Faults. These need a harness that can inject them.


async def losing_the_connection_leaves_the_outcome_unknown(h: ProviderHarness) -> None:
    joint = h.joints[0]
    await _arm_all(h)
    request, _, target = await _start_slow_move(h, joint)
    await h.advance(1.0)

    await h.disconnect()
    final = await _latest(h, request.operation_id)
    status = await h.provider.status()
    refused = await h.provider.submit(_move(h, {joint.name: target}))

    assert final.state is OperationState.OUTCOME_UNKNOWN, _why(final)
    assert not status.connected
    assert all(a.arm_state is ArmState.UNKNOWN for a in status.assemblies)
    assert all(o.kind is ValueKind.UNKNOWN for o in await h.provider.observe())
    assert refused.state is OperationState.REJECTED, _why(refused)
    assert refused.error is ErrorCode.PROVIDER_UNAVAILABLE


async def a_new_session_resumes_nothing(h: ProviderHarness) -> None:
    joint = h.joints[0]
    await _arm_all(h)
    old_session = (await h.provider.status()).session_id
    request, _, target = await _start_slow_move(h, joint)
    await h.advance(1.0)
    await h.disconnect()

    await h.reconnect()
    status = await h.provider.status()
    held = await _position(h, joint.name)
    await h.advance(2.0)
    refused = await h.provider.submit(_move(h, {joint.name: target}))

    assert status.connected
    assert status.session_id != old_session, "a reconnect must open a new session"
    assert all(a.arm_state is ArmState.DISARMED for a in status.assemblies), "not disarmed"
    assert _same(held, await _position(h, joint.name)), "the old move resumed"
    assert (await _latest(h, request.operation_id)).state is OperationState.OUTCOME_UNKNOWN
    assert refused.error is ErrorCode.NOT_ARMED, _why(refused)


async def a_stalled_joint_is_not_reported_complete(h: ProviderHarness) -> None:
    joint = h.joints[0]
    await _arm_all(h)
    await h.stall(joint.name)
    start = await _position(h, joint.name)
    target = _far_end(joint, start)
    request = _move(h, {joint.name: target})

    await h.provider.submit(request)
    final = await _until_terminal(h, request.operation_id)

    assert final.state is OperationState.FAILED, _why(final)
    assert final.error is ErrorCode.STALLED
    assert not _same(await _position(h, joint.name), target)


def run_scenario(
    factory: HarnessFactory, scenario: Scenario, *, needs_faults: bool = False
) -> None:
    """Start the provider, run one scenario, and stop the provider."""
    harness = factory()
    if needs_faults and not harness.supports_faults:
        pytest.skip("this harness cannot inject faults")

    async def main() -> None:
        await harness.provider.start()
        try:
            await scenario(harness)
        finally:
            await harness.provider.stop()

    asyncio.run(main())


class ProviderConformance:
    """Subclass this in a provider's tests and override `harness_factory`."""

    @pytest.fixture
    def harness_factory(self) -> HarnessFactory:
        raise NotImplementedError("override harness_factory to build the provider under test")

    def test_starts_disarmed_and_still(self, harness_factory: HarnessFactory) -> None:
        run_scenario(harness_factory, starts_disarmed_and_still)

    def test_refuses_motion_while_disarmed(self, harness_factory: HarnessFactory) -> None:
        run_scenario(harness_factory, refuses_motion_while_disarmed)

    def test_arming_is_per_assembly(self, harness_factory: HarnessFactory) -> None:
        run_scenario(harness_factory, arming_is_per_assembly)

    def test_disarming_stops_motion(self, harness_factory: HarnessFactory) -> None:
        run_scenario(harness_factory, disarming_stops_motion)

    def test_completes_a_move_with_evidence(self, harness_factory: HarnessFactory) -> None:
        run_scenario(harness_factory, completes_a_move_with_evidence)

    def test_moves_several_joints_in_one_operation(self, harness_factory: HarnessFactory) -> None:
        run_scenario(harness_factory, moves_several_joints_in_one_operation)

    def test_observations_say_what_they_are(self, harness_factory: HarnessFactory) -> None:
        run_scenario(harness_factory, observations_say_what_they_are)

    def test_refuses_a_target_outside_the_limits(self, harness_factory: HarnessFactory) -> None:
        run_scenario(harness_factory, refuses_a_target_outside_the_limits)

    def test_refuses_an_unknown_joint(self, harness_factory: HarnessFactory) -> None:
        run_scenario(harness_factory, refuses_an_unknown_joint)

    def test_refuses_a_request_for_another_robot(self, harness_factory: HarnessFactory) -> None:
        run_scenario(harness_factory, refuses_a_request_for_another_robot)

    def test_refuses_a_capability_it_does_not_offer(self, harness_factory: HarnessFactory) -> None:
        run_scenario(harness_factory, refuses_a_capability_it_does_not_offer)

    def test_an_expired_request_never_moves(self, harness_factory: HarnessFactory) -> None:
        run_scenario(harness_factory, an_expired_request_never_moves)

    def test_resubmitting_does_not_execute_twice(self, harness_factory: HarnessFactory) -> None:
        run_scenario(harness_factory, resubmitting_does_not_execute_twice)

    def test_refuses_a_second_writer(self, harness_factory: HarnessFactory) -> None:
        run_scenario(harness_factory, refuses_a_second_writer)

    def test_cancelling_before_execution_prevents_the_move(
        self, harness_factory: HarnessFactory
    ) -> None:
        run_scenario(harness_factory, cancelling_before_execution_prevents_the_move)

    def test_cancelling_during_execution_stops_the_joint(
        self, harness_factory: HarnessFactory
    ) -> None:
        run_scenario(harness_factory, cancelling_during_execution_stops_the_joint)

    def test_cancelling_after_completion_changes_nothing(
        self, harness_factory: HarnessFactory
    ) -> None:
        run_scenario(harness_factory, cancelling_after_completion_changes_nothing)

    def test_cancelling_an_unknown_operation_is_an_error(
        self, harness_factory: HarnessFactory
    ) -> None:
        run_scenario(harness_factory, cancelling_an_unknown_operation_is_an_error)

    def test_losing_the_connection_leaves_the_outcome_unknown(
        self, harness_factory: HarnessFactory
    ) -> None:
        run_scenario(
            harness_factory, losing_the_connection_leaves_the_outcome_unknown, needs_faults=True
        )

    def test_a_new_session_resumes_nothing(self, harness_factory: HarnessFactory) -> None:
        run_scenario(harness_factory, a_new_session_resumes_nothing, needs_faults=True)

    def test_a_stalled_joint_is_not_reported_complete(
        self, harness_factory: HarnessFactory
    ) -> None:
        run_scenario(harness_factory, a_stalled_joint_is_not_reported_complete, needs_faults=True)
