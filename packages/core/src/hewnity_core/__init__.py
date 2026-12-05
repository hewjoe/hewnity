"""The supervisor: one set of handlers that authorizes, dispatches, and records every operation."""

from .clock import Clock, SystemClock
from .errors import InvalidRequest, SupervisorError
from .grants import Grant
from .principals import SUPERVISOR_PRINCIPAL, Caller, PrincipalKind, Surface, kind_of
from .record import Check, Decision, Entry, EventSource, OperationRecord, Reported, Step
from .status import AssemblyView, SupervisorStatus
from .store import FILE_FORMAT, JsonlStore, MemoryStore, OperationStore, StoreFormatError
from .supervisor import Supervisor, SupervisorPolicy
from .timeline import TimelineLine, format_timeline, timeline

__version__ = "0.1.0"

__all__ = [
    "FILE_FORMAT",
    "SUPERVISOR_PRINCIPAL",
    "AssemblyView",
    "Caller",
    "Check",
    "Clock",
    "Decision",
    "Entry",
    "EventSource",
    "Grant",
    "InvalidRequest",
    "JsonlStore",
    "MemoryStore",
    "OperationRecord",
    "OperationStore",
    "PrincipalKind",
    "Reported",
    "Step",
    "StoreFormatError",
    "Supervisor",
    "SupervisorError",
    "SupervisorPolicy",
    "SupervisorStatus",
    "Surface",
    "SystemClock",
    "TimelineLine",
    "format_timeline",
    "kind_of",
    "timeline",
]
