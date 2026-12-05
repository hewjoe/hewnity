"""The checks a request passes before it is dispatched, in the order they are made.

1. The supervisor can tell which assemblies the request uses.
2. The principal may move them: an operator, or a grant that covers all of it.
3. The provider is connected and has those assemblies.
4. An operator armed each of them through the supervisor.
5. No other principal owns any of them.

The first failure ends the list. The provider then makes its own checks (limits, a busy
joint, the validity window); the supervisor only ever adds refusals to those.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from hewnity_contracts import ArmState, ErrorCode, OperationRequest, ProviderStatus

from . import authz
from .arming import ArmingLedger
from .grants import Grant
from .record import Check


@dataclass(frozen=True)
class Verdict:
    checks: tuple[Check, ...]  # every check made, ending with the one that failed
    refusal: ErrorCode | None  # `None` when every check passed
    assemblies: frozenset[str]  # what the request will own if it is dispatched


def check_request(
    request: OperationRequest,
    grant: Grant | None,
    status: ProviderStatus,
    arming: ArmingLedger,
    owner_of: Callable[[str], str | None],
    now: datetime,
) -> Verdict:
    principal = request.principal
    checks: list[Check] = []

    def refuse(code: ErrorCode, name: str, detail: str) -> Verdict:
        checks.append(Check(name=name, ok=False, detail=detail))
        return Verdict(tuple(checks), code, frozenset())

    assemblies = authz.assemblies_used(request)
    if assemblies is None:
        return refuse(
            ErrorCode.UNSUPPORTED,
            "capability",
            f"the supervisor cannot tell which assemblies {request.capability} uses,"
            " so it cannot check arming or ownership",
        )

    authority = authz.may_move(principal, grant, assemblies, authz.speed_asked(request), now)
    checks.append(authority)
    if not authority.ok:
        return Verdict(tuple(checks), ErrorCode.UNAUTHORIZED, frozenset())

    if not status.connected:
        return refuse(ErrorCode.PROVIDER_UNAVAILABLE, "provider", "the provider is not connected")
    reported = {assembly.name: assembly for assembly in status.assemblies}
    unknown = sorted(assemblies - set(reported))
    if unknown:
        return refuse(ErrorCode.UNKNOWN_TARGET, "target", f"no assembly named {', '.join(unknown)}")

    wanted = sorted(assemblies)
    armed_by: list[str] = []
    for assembly in wanted:
        held = arming.get(assembly)
        if held is not None:
            armed_by.append(f"{assembly} armed by {held.by}")
            continue
        why = arming.why_ended(assembly)
        if why is not None:
            detail = f"{assembly} is disarmed: {why}"
        elif reported[assembly].arm_state is ArmState.ARMED:
            detail = f"{assembly} was not armed through the supervisor; arm it again"
        else:
            detail = f"{assembly} is disarmed"
        return refuse(ErrorCode.NOT_ARMED, "arming", detail)
    checks.append(Check(name="arming", ok=True, detail=", ".join(armed_by)))

    for assembly in wanted:
        owner = owner_of(assembly)
        if owner is not None and owner != principal:
            return refuse(
                ErrorCode.RESOURCE_BUSY,
                "ownership",
                f"{assembly} is owned by {owner}, which has an unfinished operation on it",
            )
    checks.append(
        Check(name="ownership", ok=True, detail=f"{', '.join(wanted)} owned by {principal}")
    )
    return Verdict(tuple(checks), None, assemblies)
