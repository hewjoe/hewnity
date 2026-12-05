"""How this package logs: fixed words and identifiers, never free text.

Task text, arguments, and a provider's messages can carry what a person said or did.
They are kept in the operation record and never written to a log (ground rule 8).
"""

import logging

from hewnity_contracts import OperationRequest

_log = logging.getLogger("hewnity_core")


def say(level: int, what: str, /, **fields: object) -> None:
    """Log one line. Each field is also set on the log record, for structured handlers."""
    shown = " ".join(f"{name}={value}" for name, value in fields.items() if value is not None)
    _log.log(level, "%s %s", what, shown, extra=fields, stacklevel=2)


def about(request: OperationRequest) -> dict[str, object]:
    """The fields every line about an operation carries."""
    return {
        "operation_id": str(request.operation_id),
        "trace_id": request.trace_id,
        "capability": request.capability,
    }


def failure(what: str, request: OperationRequest | None) -> None:
    """Log an unexpected exception with its traceback. Call it while handling one."""
    _log.exception(what, extra={} if request is None else about(request), stacklevel=2)
