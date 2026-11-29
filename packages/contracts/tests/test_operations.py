from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from hewnity_contracts import (
    INITIAL_STATES,
    TERMINAL_STATES,
    ErrorCode,
    JointMoveArgs,
    JointMoveRequest,
    NavigateToRequest,
    OperationEvent,
    OperationState,
    ValueKind,
    can_transition,
    check_history,
    parse_operation_request,
    parse_operation_request_json,
    state_from_goal_status,
)
from pydantic import ValidationError

NOW = datetime(2026, 11, 28, 9, 0, tzinfo=UTC)


def move_data(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "capability": "joint.move",
        "robot_id": "inmoov-joe",
        "principal": "operator:joe",
        "issued_at": NOW,
        "args": {"targets": {"head.rothead": 0.35}},
    }
    data.update(overrides)
    return data


def test_a_normal_history_is_legal() -> None:
    check_history(
        [
            OperationState.ACCEPTED,
            OperationState.RUNNING,
            OperationState.RUNNING,
            OperationState.CANCELLING,
            OperationState.CANCELLED,
        ]
    )


def test_an_operation_may_finish_before_its_cancel_takes_effect() -> None:
    assert can_transition(OperationState.CANCELLING, OperationState.COMPLETED)


@pytest.mark.parametrize("state", sorted(TERMINAL_STATES))
def test_nothing_follows_a_terminal_state(state: OperationState) -> None:
    assert not any(can_transition(state, following) for following in OperationState)


def test_the_first_state_is_accepted_rejected_or_expired() -> None:
    assert {s for s in OperationState if can_transition(None, s)} == INITIAL_STATES


def test_completion_must_pass_through_running() -> None:
    with pytest.raises(ValueError, match="may not follow accepted"):
        check_history([OperationState.ACCEPTED, OperationState.COMPLETED])


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_targets_are_refused(value: float) -> None:
    with pytest.raises(ValidationError):
        JointMoveArgs(targets={"head.rothead": value})


def test_a_move_needs_at_least_one_target() -> None:
    with pytest.raises(ValidationError):
        JointMoveArgs(targets={})


@pytest.mark.parametrize("name", ["rothead", "head.", "head.rot head", "1head.neck", "a.b.c"])
def test_joint_names_are_assembly_dot_joint(name: str) -> None:
    with pytest.raises(ValidationError):
        JointMoveArgs(targets={name: 0.0})


def test_speed_must_be_positive() -> None:
    with pytest.raises(ValidationError):
        JointMoveArgs(targets={"head.neck": 0.1}, max_speed=0.0)


def test_unknown_fields_are_refused() -> None:
    with pytest.raises(ValidationError):
        parse_operation_request(move_data(speed_limit_override=True))


@pytest.mark.parametrize(
    "principal", ["joe", "robot:joe", "operator:", "operator:Joe Hewitt", "agent conversation"]
)
def test_principals_are_kind_colon_name(principal: str) -> None:
    with pytest.raises(ValidationError):
        parse_operation_request(move_data(principal=principal))


def test_the_validity_window_must_follow_issue_time() -> None:
    with pytest.raises(ValidationError, match="valid_until"):
        parse_operation_request(move_data(valid_until=NOW - timedelta(seconds=1)))


def test_naive_timestamps_are_refused() -> None:
    with pytest.raises(ValidationError):
        parse_operation_request(move_data(issued_at=datetime(2026, 11, 28, 9, 0)))


def test_the_capability_selects_the_request_model() -> None:
    move = parse_operation_request(move_data())
    go = parse_operation_request(
        move_data(
            capability="navigation.go_to", robot_id="rover-1", args={"x": 1.0, "y": 2.0, "yaw": 0.0}
        )
    )

    assert isinstance(move, JointMoveRequest)
    assert isinstance(go, NavigateToRequest)
    assert go.args.frame == "map"


def test_an_unknown_capability_is_refused() -> None:
    with pytest.raises(ValidationError):
        parse_operation_request(move_data(capability="power.switch"))


def test_a_request_survives_json() -> None:
    original = parse_operation_request(move_data(task="look left"))

    assert parse_operation_request_json(original.model_dump_json()) == original


def test_each_request_gets_its_own_id() -> None:
    first = parse_operation_request(move_data())
    second = parse_operation_request(move_data())

    assert first.operation_id != second.operation_id


def test_requests_are_immutable() -> None:
    request = parse_operation_request(move_data())

    with pytest.raises(ValidationError):
        request.robot_id = "someone-else"  # type: ignore[misc]


@pytest.mark.parametrize(
    "state", [OperationState.REJECTED, OperationState.EXPIRED, OperationState.FAILED]
)
def test_a_refusal_or_failure_needs_a_reason(state: OperationState) -> None:
    with pytest.raises(ValidationError, match="error code"):
        OperationEvent(operation_id=uuid4(), state=state, at=NOW)


@pytest.mark.parametrize("evidence", [None, ValueKind.UNKNOWN])
def test_completion_needs_evidence(evidence: ValueKind | None) -> None:
    with pytest.raises(ValidationError, match="evidence"):
        OperationEvent(
            operation_id=uuid4(), state=OperationState.COMPLETED, at=NOW, evidence=evidence
        )


def test_a_completed_event_reports_its_evidence() -> None:
    event = OperationEvent(
        operation_id=uuid4(),
        state=OperationState.COMPLETED,
        at=NOW,
        evidence=ValueKind.COMMANDED,
    )

    assert event.terminal
    assert event.evidence is ValueKind.COMMANDED


def test_a_rejection_carries_its_code() -> None:
    event = OperationEvent(
        operation_id=uuid4(), state=OperationState.REJECTED, at=NOW, error=ErrorCode.NOT_ARMED
    )

    assert event.terminal
    assert event.error is ErrorCode.NOT_ARMED


def test_ros_goal_status_codes_map_to_states() -> None:
    assert [state_from_goal_status(code) for code in range(1, 7)] == [
        OperationState.ACCEPTED,
        OperationState.RUNNING,
        OperationState.CANCELLING,
        OperationState.COMPLETED,
        OperationState.CANCELLED,
        OperationState.FAILED,
    ]
    assert state_from_goal_status(0) is OperationState.OUTCOME_UNKNOWN
    assert state_from_goal_status(99) is OperationState.OUTCOME_UNKNOWN
