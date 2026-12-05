"""Errors for calls that have no operation to carry the outcome."""

from hewnity_contracts import ErrorCode
from pydantic import ValidationError


class SupervisorError(Exception):
    """A refused or failed call that is not an operation.

    Arming, disarming, granting, and cancelling are calls, so a refusal is raised.
    A refused `submit` is never raised: it becomes a rejected operation with a record.
    """

    def __init__(self, code: ErrorCode, message: str = "") -> None:
        super().__init__(message or code.value)
        self.code = code
        self.message = message or code.value


class InvalidRequest(ValueError):
    """The input cannot be expressed as a contract request, so no operation exists."""


def problems(error: ValidationError) -> str:
    """Say what is wrong with some input without repeating the input."""
    return "; ".join(
        f"{'.'.join(str(part) for part in problem['loc']) or 'request'}: {problem['msg']}"
        for problem in error.errors(include_input=False, include_url=False)
    )
