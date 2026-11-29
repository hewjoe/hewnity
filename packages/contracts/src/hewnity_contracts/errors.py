"""Reason codes for refusals and failures."""

from enum import StrEnum


class ErrorCode(StrEnum):
    NOT_ARMED = "not_armed"
    OUT_OF_RANGE = "out_of_range"
    UNKNOWN_TARGET = "unknown_target"
    WRONG_ROBOT = "wrong_robot"
    UNAUTHORIZED = "unauthorized"
    RESOURCE_BUSY = "resource_busy"
    EXPIRED = "expired"
    UNSUPPORTED = "unsupported"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    UNKNOWN_OPERATION = "unknown_operation"
    STALLED = "stalled"
    INTERNAL = "internal"


class ProviderError(Exception):
    """Raised by provider calls that are not operations, such as arming or cancelling."""

    def __init__(self, code: ErrorCode, message: str = "") -> None:
        super().__init__(message or code.value)
        self.code = code
        self.message = message or code.value
