"""The authorization rules on their own: who may do what, with no supervisor and no provider."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from hewnity_contracts import (
    JointMoveArgs,
    JointMoveRequest,
    NavigateToArgs,
    NavigateToRequest,
)
from hewnity_core import Check, Grant, PrincipalKind, kind_of
from hewnity_core.authz import (
    assemblies_used,
    may_arm,
    may_cancel,
    may_disarm,
    may_grant,
    may_move,
    speed_asked,
)
from pydantic import ValidationError

NOW = datetime(2026, 11, 28, 9, 0, tzinfo=UTC)
HEAD = frozenset({"head"})


def a_grant(**changes: object) -> Grant:
    values: dict[str, object] = {
        "grant_id": uuid4(),
        "grantee": "agent:conversation",
        "granted_by": "operator:joe",
        "assemblies": ("head",),
        "max_speed": 0.5,
        "issued_at": NOW,
        "expires_at": NOW + timedelta(minutes=10),
    }
    values.update(changes)
    return Grant.model_validate(values)


@pytest.mark.parametrize(
    ("principal", "kind"),
    [
        ("operator:joe", PrincipalKind.OPERATOR),
        ("agent:conversation", PrincipalKind.AGENT),
        ("teleop:gamepad", PrincipalKind.TELEOP),
        ("system:supervisor", PrincipalKind.SYSTEM),
    ],
)
def test_a_principal_id_names_its_kind(principal: str, kind: PrincipalKind) -> None:
    assert kind_of(principal) is kind


@pytest.mark.parametrize("rule", [may_arm, may_disarm, may_grant])
def test_arming_disarming_and_granting_are_for_operators_only(
    rule: Callable[[str], Check],
) -> None:
    allowed = [p for p in ("operator:joe", "agent:a", "teleop:t", "system:s") if rule(p).ok]

    assert allowed == ["operator:joe"]


@pytest.mark.parametrize(
    ("principal", "requested_by", "allowed"),
    [
        ("operator:joe", "operator:joe", True),
        ("operator:joe", "agent:conversation", True),
        ("operator:joe", "operator:sam", True),
        ("agent:conversation", "agent:conversation", True),
        ("agent:conversation", "agent:planner", False),
        ("agent:conversation", "operator:joe", False),
        ("teleop:gamepad", "teleop:gamepad", True),
        ("teleop:gamepad", "agent:conversation", False),
        ("system:recorder", "operator:joe", False),
    ],
)
def test_an_operator_cancels_anything_and_anyone_else_only_their_own(
    principal: str, requested_by: str, allowed: bool
) -> None:
    assert may_cancel(principal, requested_by).ok is allowed


def test_an_operator_moves_without_a_grant() -> None:
    assert may_move("operator:joe", None, HEAD, None, NOW).ok


@pytest.mark.parametrize("principal", ["agent:conversation", "teleop:gamepad", "system:recorder"])
def test_nobody_else_moves_without_a_grant(principal: str) -> None:
    assert not may_move(principal, None, HEAD, 0.1, NOW).ok


@pytest.mark.parametrize(
    ("assemblies", "speed", "seconds_after_issue", "allowed"),
    [
        (HEAD, 0.5, 0, True),
        (HEAD, 0.1, 599, True),
        (HEAD, 0.1, 600, False),  # the grant has ended at its expiry time
        (HEAD, 0.500001, 0, False),  # above the ceiling
        (HEAD, None, 0, False),  # no stated speed: nothing bounds it
        (frozenset({"leftArm"}), 0.1, 0, False),
        (frozenset({"head", "leftArm"}), 0.1, 0, False),  # only partly covered
    ],
)
def test_a_grant_covers_exactly_what_it_says(
    assemblies: frozenset[str], speed: float | None, seconds_after_issue: int, allowed: bool
) -> None:
    now = NOW + timedelta(seconds=seconds_after_issue)

    assert may_move("agent:conversation", a_grant(), assemblies, speed, now).ok is allowed


def test_a_grant_is_no_use_to_anyone_but_its_grantee() -> None:
    assert not may_move("agent:planner", a_grant(), HEAD, 0.1, NOW).ok


@pytest.mark.parametrize(
    "changes",
    [
        {"grantee": "operator:sam"},  # an operator needs no grant
        {"granted_by": "agent:conversation"},  # only an operator issues one
        {"granted_by": "system:supervisor"},
        {"assemblies": ()},
        {"assemblies": ("head", "head")},
        {"assemblies": ("leftArm", "head")},
        {"max_speed": 0.0},
        {"max_speed": float("inf")},
        {"expires_at": NOW},
        {"expires_at": None},
        {"scope": "everything"},
    ],
)
def test_a_grant_that_is_open_ended_unlimited_or_self_issued_cannot_be_built(
    changes: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        a_grant(**changes)


def test_the_supervisor_can_scope_joint_moves_and_nothing_else_yet() -> None:
    move = JointMoveRequest(
        robot_id="test-robot",
        principal="operator:joe",
        issued_at=NOW,
        args=JointMoveArgs(
            targets={"head.rothead": 0.1, "head.neck": 0.2, "leftArm.bicep": 0.3}, max_speed=0.4
        ),
    )
    drive = NavigateToRequest(
        robot_id="test-robot",
        principal="operator:joe",
        issued_at=NOW,
        args=NavigateToArgs(x=1.0, y=0.0, yaw=0.0),
    )

    assert assemblies_used(move) == {"head", "leftArm"}
    assert speed_asked(move) == 0.4
    assert assemblies_used(drive) is None
    assert speed_asked(drive) is None
