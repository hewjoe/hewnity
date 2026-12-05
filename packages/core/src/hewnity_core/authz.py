"""The authorization rules, as pure functions of who is asking and what they hold.

The rules are code. Nothing here reads a profile, a setting, or any field a caller
controls except the request being judged, so no surface and no language model can
widen what a principal may do (ground rules 2 and 6).

| Action | Operator | Agent, teleop, system |
|---|---|---|
| Read status, a record, or an operation's events | yes | yes |
| Arm, disarm | yes | no |
| Issue or revoke a grant | yes | no |
| Move | yes | only inside a grant an operator issued |
| Cancel | any operation | only its own |
"""

from datetime import datetime

from hewnity_contracts import JointMoveRequest, OperationRequest, assembly_of

from .grants import Grant
from .principals import PrincipalKind, kind_of
from .record import Check

AUTHORITY = "authority"


def _is_operator(principal: str) -> bool:
    return kind_of(principal) is PrincipalKind.OPERATOR


def _operator_only(principal: str, action: str) -> Check:
    if _is_operator(principal):
        return Check(name=AUTHORITY, ok=True, detail=f"{principal} is an operator")
    return Check(
        name=AUTHORITY, ok=False, detail=f"only an operator may {action}; {principal} is not one"
    )


def may_arm(principal: str) -> Check:
    return _operator_only(principal, "arm")


def may_disarm(principal: str) -> Check:
    return _operator_only(principal, "disarm")


def may_grant(principal: str) -> Check:
    return _operator_only(principal, "issue or revoke a grant")


def may_cancel(principal: str, requested_by: str) -> Check:
    """An operator may cancel anything. Anyone else may cancel only what they asked for."""
    if _is_operator(principal):
        return Check(name=AUTHORITY, ok=True, detail=f"{principal} is an operator")
    if principal == requested_by:
        return Check(name=AUTHORITY, ok=True, detail=f"{principal} asked for this operation")
    return Check(
        name=AUTHORITY,
        ok=False,
        detail=f"{principal} may cancel only its own operations; this one is {requested_by}'s",
    )


def may_move(
    principal: str,
    grant: Grant | None,
    assemblies: frozenset[str],
    max_speed: float | None,
    now: datetime,
) -> Check:
    """An operator may move. Anyone else needs a live grant that covers the whole request."""
    if _is_operator(principal):
        return Check(name=AUTHORITY, ok=True, detail=f"{principal} is an operator")

    def refuse(detail: str) -> Check:
        return Check(name=AUTHORITY, ok=False, detail=detail)

    if grant is None or grant.grantee != principal:
        return refuse(f"{principal} holds no grant")
    source = f"the grant from {grant.granted_by}"
    if not grant.active(now):
        return refuse(f"{source} expired at {grant.expires_at.isoformat()}")
    outside = sorted(assemblies - set(grant.assemblies))
    if outside:
        return refuse(f"{source} covers {', '.join(grant.assemblies)}, not {', '.join(outside)}")
    if max_speed is None:
        return refuse(f"{source} needs a stated speed of at most {grant.max_speed:g} rad/s")
    if max_speed > grant.max_speed:
        return refuse(f"{source} allows at most {grant.max_speed:g} rad/s, not {max_speed:g}")
    return Check(
        name=AUTHORITY,
        ok=True,
        detail=(
            f"{source} covers {', '.join(grant.assemblies)} at up to {grant.max_speed:g} rad/s"
            f" until {grant.expires_at.isoformat()}"
        ),
    )


def assemblies_used(request: OperationRequest) -> frozenset[str] | None:
    """The assemblies a request would move, or `None` when the contracts do not say."""
    if isinstance(request, JointMoveRequest):
        return frozenset(assembly_of(joint) for joint in request.args.targets)
    return None


def speed_asked(request: OperationRequest) -> float | None:
    """The speed cap a request states, in radians per second."""
    if isinstance(request, JointMoveRequest):
        return request.args.max_speed
    return None
