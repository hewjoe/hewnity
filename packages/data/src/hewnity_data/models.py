"""What the data plane hands back: the facts of a recording, its episodes, and their frames."""

from enum import StrEnum
from typing import Literal

from hewnity_contracts import (
    Contract,
    JointName,
    Observation,
    RobotId,
    Target,
)
from pydantic import Field


class RefusalReason(StrEnum):
    """Why the recorder did not write a value."""

    UNCATALOGUED = "uncatalogued"  # the name maps to no metric in the catalog
    MEDIA_NOT_ALLOWED = "media_not_allowed"  # media tier or personal data, and media is off
    UNIT_MISMATCH = "unit_mismatch"  # the catalog gives the metric a different unit
    MEASURED_ON_VIRTUAL_TARGET = "measured_on_virtual_target"  # no hardware, no measurement


class Refusal(Contract):
    """How often the recorder refused one name for one reason."""

    reason: RefusalReason
    name: str
    count: int = Field(gt=0)


class RecordingInfo(Contract):
    """What a recording says about itself, from its `hewnity.recording` metadata."""

    format: Literal["hewnity.recording/v0"]
    robot_id: RobotId
    target: Target
    contract_version: str
    provider_id: str
    provider_version: str
    recorder_version: str
    media_allowed: bool


class Sample(Contract):
    """One recorded observation, with the catalog metric it was recorded under."""

    metric: str
    joint: JointName | None
    observation: Observation
