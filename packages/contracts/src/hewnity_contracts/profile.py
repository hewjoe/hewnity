"""The profile manifest: what composes into a robot you can bring up.

This is the schema only. Resolving `compose` references and generating launch
files belongs to the profiles lane.
"""

from typing import Annotated, Literal, Self

from pydantic import ConfigDict, Field, StringConstraints, model_validator

from .base import Contract
from .names import CapabilityName, JointName, RobotId
from .provider import Target

PROFILE_SCHEMA = "hewnity.profile/v0"

Duration = Annotated[str, StringConstraints(pattern=r"^[1-9][0-9]*(s|m|h)$")]


class RobotRef(Contract):
    id: RobotId
    family: Annotated[str, StringConstraints(min_length=1)]


class ControllerWiring(Contract):
    driver: str
    port: str | None = None


class PowerDomain(Contract):
    switch: Literal["manual", "relay", "none"] = "manual"
    sensed: bool = False


class JointWiring(Contract):
    controller: str
    pin: int | None = Field(default=None, ge=0)
    power: str | None = None


class Wiring(Contract):
    """What is physically true of one robot. Used by the hardware target only."""

    controllers: dict[str, ControllerWiring] = Field(default_factory=dict[str, ControllerWiring])
    power_domains: dict[str, PowerDomain] = Field(default_factory=dict[str, PowerDomain])
    joints: dict[JointName, JointWiring] = Field(default_factory=dict[JointName, JointWiring])

    @model_validator(mode="after")
    def _references_resolve(self) -> Self:
        for name, joint in self.joints.items():
            if joint.controller not in self.controllers:
                raise ValueError(f"{name} names unknown controller '{joint.controller}'")
            if joint.power is not None and joint.power not in self.power_domains:
                raise ValueError(f"{name} names unknown power domain '{joint.power}'")
        return self


class TargetConfig(Contract):
    provider: str | None = None
    hardware: str | None = None
    driver: str | None = None
    world: str | None = None
    source: str | None = None


class TelemetryConfig(Contract):
    ring: Duration = "10m"


class RecorderConfig(Contract):
    telemetry: TelemetryConfig = TelemetryConfig()
    media: bool = False


class AgentConfig(Contract):
    enabled: bool = False
    tools: tuple[CapabilityName, ...] = ()


class ApiConfig(Contract):
    bind: str = "127.0.0.1:8640"


class Services(Contract):
    recorder: RecorderConfig = RecorderConfig()
    agent: AgentConfig = AgentConfig()
    api: ApiConfig = ApiConfig()


class Profile(Contract):
    model_config = ConfigDict(populate_by_name=True)

    schema_version: Literal["hewnity.profile/v0"] = Field(alias="schema")
    robot: RobotRef
    compose: tuple[str, ...] = ()
    calibration: str | None = None
    wiring: Wiring = Wiring()
    capabilities: dict[CapabilityName, str] = Field(min_length=1)
    targets: dict[Target, TargetConfig] = Field(min_length=1)
    services: Services = Services()
