"""Build the envelope around what a caller asked for.

The caller supplies a capability, its arguments, and optionally a validity window, task
text, and a trace ID. Everything else is the supervisor's: the operation ID, the robot,
the principal, the issue time, and the expiry.
"""

import re
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from uuid import UUID

from hewnity_contracts import Contract, JointMoveRequest, OperationRequest, parse_operation_request
from pydantic import ValidationError

from .errors import InvalidRequest, problems
from .grants import Grant

# The W3C trace-context form, which is what OpenTelemetry uses (HEW-ADR-0008).
_TRACE_ID = re.compile(r"[0-9a-f]{32}")


def build_request(
    *,
    principal: str,
    robot_id: str,
    capability: str,
    args: Mapping[str, object] | Contract,
    valid_for: timedelta,
    task: str,
    trace_id: str | None,
    grant: Grant | None,
    now: datetime,
    new_id: Callable[[], UUID],
) -> tuple[OperationRequest, str]:
    """Return the request, and a note in words if the supervisor set its speed cap.

    `InvalidRequest` means the input cannot be expressed as a contract request.
    """
    if valid_for <= timedelta(0):
        raise InvalidRequest("valid_for must be positive")
    if trace_id is not None and not _TRACE_ID.fullmatch(trace_id):
        raise InvalidRequest("trace_id must be 32 lowercase hexadecimal characters")
    under_grant = grant is not None and grant.active(now)
    valid_until = now + valid_for
    if grant is not None and under_grant:
        # Motion under a grant must not begin after the grant has ended.
        valid_until = min(valid_until, grant.expires_at)
    try:
        request = parse_operation_request(
            {
                "operation_id": new_id(),
                "robot_id": robot_id,
                "principal": principal,
                "issued_at": now,
                "valid_until": valid_until,
                "task": task,
                "trace_id": trace_id or new_id().hex,
                "capability": capability,
                "args": args.model_dump() if isinstance(args, Contract) else dict(args),
            }
        )
    except ValidationError as error:
        raise InvalidRequest(problems(error)) from error
    if (
        grant is not None
        and under_grant
        and isinstance(request, JointMoveRequest)
        and request.args.max_speed is None
    ):
        # A request under a grant that names no speed gets the ceiling as its cap, so
        # the provider's own default can never carry it past the ceiling.
        capped = request.args.model_copy(update={"max_speed": grant.max_speed})
        note = f"no speed was named; capped at the grant's {grant.max_speed:g} rad/s"
        return request.model_copy(update={"args": capped}), note
    return request, ""
