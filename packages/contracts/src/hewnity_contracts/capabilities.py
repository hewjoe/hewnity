"""Capabilities: named operations with typed arguments and a default safety class.

One definition here is what generates a command, an HTTP route, and an agent tool.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Any

from pydantic import Field, FiniteFloat

from .base import Contract
from .names import JointName


class SafetyClass(StrEnum):
    """How an agent may use a capability (HEW-ADR-0006)."""

    FREE = "free"  # may be called without a check
    PREFLIGHT = "preflight"  # checked against limits and the model before dispatch
    CONFIRM = "confirm"  # an operator confirms each call
    NEVER = "never"  # no agent tool is generated


class JointMoveArgs(Contract):
    """Move joints to absolute positions."""

    targets: dict[JointName, FiniteFloat] = Field(
        min_length=1, description="Target position for each joint, in radians."
    )
    max_speed: Annotated[FiniteFloat, Field(gt=0)] | None = Field(
        default=None,
        description="Speed cap in radians per second. The provider applies its own limit too.",
    )


class NavigateToArgs(Contract):
    """Drive a mobile base to a pose."""

    frame: str = Field(default="map", min_length=1, description="Coordinate frame of the pose.")
    x: FiniteFloat = Field(description="Metres.")
    y: FiniteFloat = Field(description="Metres.")
    yaw: FiniteFloat = Field(description="Heading in radians.")


@dataclass(frozen=True)
class CapabilitySpec:
    """The definition of one capability."""

    name: str
    summary: str
    args: type[Contract]
    default_safety_class: SafetyClass

    def args_json_schema(self) -> dict[str, Any]:
        return self.args.model_json_schema()


CAPABILITIES: Mapping[str, CapabilitySpec] = MappingProxyType(
    {
        spec.name: spec
        for spec in (
            CapabilitySpec(
                name="joint.move",
                summary="Move one or more joints to absolute positions.",
                args=JointMoveArgs,
                default_safety_class=SafetyClass.PREFLIGHT,
            ),
            CapabilitySpec(
                name="navigation.go_to",
                summary="Drive a mobile base to a pose.",
                args=NavigateToArgs,
                default_safety_class=SafetyClass.PREFLIGHT,
            ),
        )
    }
)
