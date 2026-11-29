"""Shared contracts for Hewnity. Every lane depends on this package and on nothing sideways."""

from .base import Contract
from .capabilities import (
    CAPABILITIES,
    CapabilitySpec,
    JointMoveArgs,
    NavigateToArgs,
    SafetyClass,
)
from .errors import ErrorCode, ProviderError
from .metrics import CATALOG, Cadence, MetricSpec, PrivacyClass, Tier, lookup
from .names import (
    AssemblyName,
    CapabilityName,
    JointName,
    PrincipalId,
    RobotId,
    assembly_of,
)
from .operations import (
    INITIAL_STATES,
    TERMINAL_STATES,
    JointMoveRequest,
    NavigateToRequest,
    OperationEnvelope,
    OperationEvent,
    OperationRequest,
    OperationState,
    can_transition,
    check_history,
    operation_request_json_schema,
    parse_operation_request,
    parse_operation_request_json,
    state_from_goal_status,
)
from .profile import PROFILE_SCHEMA, Profile
from .provider import (
    VIRTUAL_TARGETS,
    ArmState,
    AssemblyStatus,
    Provider,
    ProviderInfo,
    ProviderStatus,
    Target,
)
from .units import Unit, deg_to_rad, rad_to_deg
from .values import Observation, ValueKind
from .version import CONTRACT_VERSION

__version__ = CONTRACT_VERSION

__all__ = [
    "CAPABILITIES",
    "CATALOG",
    "CONTRACT_VERSION",
    "INITIAL_STATES",
    "PROFILE_SCHEMA",
    "TERMINAL_STATES",
    "VIRTUAL_TARGETS",
    "ArmState",
    "AssemblyName",
    "AssemblyStatus",
    "Cadence",
    "CapabilityName",
    "CapabilitySpec",
    "Contract",
    "ErrorCode",
    "JointMoveArgs",
    "JointMoveRequest",
    "JointName",
    "MetricSpec",
    "NavigateToArgs",
    "NavigateToRequest",
    "Observation",
    "OperationEnvelope",
    "OperationEvent",
    "OperationRequest",
    "OperationState",
    "PrincipalId",
    "PrivacyClass",
    "Profile",
    "Provider",
    "ProviderError",
    "ProviderInfo",
    "ProviderStatus",
    "RobotId",
    "SafetyClass",
    "Target",
    "Tier",
    "Unit",
    "ValueKind",
    "assembly_of",
    "can_transition",
    "check_history",
    "deg_to_rad",
    "lookup",
    "operation_request_json_schema",
    "parse_operation_request",
    "parse_operation_request_json",
    "rad_to_deg",
    "state_from_goal_status",
]
