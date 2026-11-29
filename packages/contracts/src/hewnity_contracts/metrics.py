"""The metric catalog: the reviewed list of what the platform collects (HEW-ADR-0008).

Code may emit only metrics listed here. Adding one is a contract change.
"""

from enum import StrEnum
from typing import Annotated, Self

from pydantic import Field, StringConstraints, model_validator

from .base import Contract
from .units import Unit


class Tier(StrEnum):
    OPERATIONS = "operations"  # always on, durable
    TELEMETRY = "telemetry"  # always on, ring buffer
    MEDIA = "media"  # off unless the profile allows it


class PrivacyClass(StrEnum):
    NONE = "none"  # says nothing about a person
    OPERATIONAL = "operational"  # could reveal activity patterns in the home
    PERSONAL = "personal"  # images, sound, or anything that identifies a person


class Cadence(StrEnum):
    FRAME = "frame"  # once per recording frame, at the profile's rate
    PERIODIC = "periodic"  # on a fixed period
    EVENT = "event"  # when something happens


class MetricSpec(Contract):
    name: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")]
    description: str = Field(min_length=1)
    unit: Unit
    source: Annotated[str, StringConstraints(pattern=r"^(provider|supervisor|recorder|host)$")]
    cadence: Cadence
    period_s: float | None = Field(default=None, gt=0)
    tier: Tier
    privacy: PrivacyClass
    labels: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _is_consistent(self) -> Self:
        if (self.cadence is Cadence.PERIODIC) != (self.period_s is not None):
            raise ValueError("period_s is set exactly when cadence is 'periodic'")
        if self.tier is Tier.MEDIA and self.privacy is not PrivacyClass.PERSONAL:
            raise ValueError("media is always personal data")
        return self


def _frame(name: str, description: str, unit: Unit) -> MetricSpec:
    return MetricSpec(
        name=name,
        description=description,
        unit=unit,
        source="provider",
        cadence=Cadence.FRAME,
        tier=Tier.TELEMETRY,
        privacy=PrivacyClass.NONE,
        labels=("robot_id", "joint"),
    )


CATALOG: tuple[MetricSpec, ...] = (
    _frame("joint.position.commanded", "Position sent to the joint.", Unit.RADIAN),
    _frame("joint.position.observed", "Joint position, with its value kind.", Unit.RADIAN),
    _frame(
        "joint.velocity.observed", "Joint velocity, with its value kind.", Unit.RADIAN_PER_SECOND
    ),
    _frame("joint.current", "Motor current, where the hardware reports it.", Unit.AMPERE),
    _frame("joint.temperature", "Motor temperature, where reported.", Unit.DEGREE_CELSIUS),
    MetricSpec(
        name="power.rail.voltage",
        description="Voltage of a power domain, where it is sensed.",
        unit=Unit.VOLT,
        source="provider",
        cadence=Cadence.FRAME,
        tier=Tier.TELEMETRY,
        privacy=PrivacyClass.NONE,
        labels=("robot_id", "power_domain"),
    ),
    MetricSpec(
        name="control.loop.duration",
        description="Time one control cycle took.",
        unit=Unit.SECOND,
        source="provider",
        cadence=Cadence.FRAME,
        tier=Tier.TELEMETRY,
        privacy=PrivacyClass.NONE,
        labels=("robot_id",),
    ),
    MetricSpec(
        name="host.cpu.utilization",
        description="Share of CPU in use on the robot's computer.",
        unit=Unit.RATIO,
        source="host",
        cadence=Cadence.PERIODIC,
        period_s=1.0,
        tier=Tier.TELEMETRY,
        privacy=PrivacyClass.NONE,
        labels=("host",),
    ),
    MetricSpec(
        name="host.memory.used",
        description="Memory in use on the robot's computer.",
        unit=Unit.BYTE,
        source="host",
        cadence=Cadence.PERIODIC,
        period_s=1.0,
        tier=Tier.TELEMETRY,
        privacy=PrivacyClass.NONE,
        labels=("host",),
    ),
    MetricSpec(
        name="operation.count",
        description="Operations by capability, principal kind, and final state.",
        unit=Unit.COUNT,
        source="supervisor",
        cadence=Cadence.EVENT,
        tier=Tier.OPERATIONS,
        privacy=PrivacyClass.OPERATIONAL,
        labels=("robot_id", "capability", "principal_kind", "state"),
    ),
    MetricSpec(
        name="operation.duration",
        description="Time from acceptance to the terminal state.",
        unit=Unit.SECOND,
        source="supervisor",
        cadence=Cadence.EVENT,
        tier=Tier.OPERATIONS,
        privacy=PrivacyClass.OPERATIONAL,
        labels=("robot_id", "capability", "state"),
    ),
    MetricSpec(
        name="recorder.dropped.count",
        description="Samples the recorder dropped to stay inside its budget.",
        unit=Unit.COUNT,
        source="recorder",
        cadence=Cadence.EVENT,
        tier=Tier.OPERATIONS,
        privacy=PrivacyClass.NONE,
        labels=("robot_id", "tier"),
    ),
)

_BY_NAME = {metric.name: metric for metric in CATALOG}


def lookup(name: str) -> MetricSpec:
    """Return the catalog entry for a metric, or raise `KeyError` if it is not listed."""
    return _BY_NAME[name]
