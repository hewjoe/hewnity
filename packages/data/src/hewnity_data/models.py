"""What the data plane hands back: the facts of a recording, its episodes, and their frames."""

from enum import StrEnum
from typing import Literal
from uuid import UUID

from hewnity_contracts import (
    CapabilityName,
    Contract,
    ErrorCode,
    JointName,
    Observation,
    OperationState,
    PrincipalId,
    RobotId,
    Target,
    Unit,
    ValueKind,
)
from pydantic import AwareDatetime, Field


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


class Revisions(Contract):
    """The revisions a recording can name today. Sketch 4 also wants calibration and platform."""

    provider: str = Field(description="Provider ID and version, as `id@version`.")
    contracts: str
    recorder: str


class Episode(Contract):
    """One operation as an episode: the metadata record of interface sketch 4.

    The sketch's `profile`, `granted_by`, `revisions.calibration`, and `revisions.hewnity`
    are absent because no contract carries them yet. Its `fps` is a property of a frame
    table, not of the episode.
    """

    episode_id: UUID = Field(description="The operation ID.")
    robot_id: RobotId
    target: Target
    capability: CapabilityName
    task: str
    principal: PrincipalId
    outcome: OperationState = Field(description="Always a terminal state.")
    outcome_recorded: bool = Field(
        description="False when the recording holds no terminal event. The outcome is then "
        "`outcome_unknown` because nothing establishes it."
    )
    evidence: ValueKind | None
    error: ErrorCode | None
    message: str
    revisions: Revisions
    trace_id: str | None
    t_start: AwareDatetime = Field(
        description="The time of the operation's first event, on the provider's clock."
    )
    duration_s: float = Field(description="From the first event to the terminal event.")


class Frame(Contract):
    """One row of a frame table. Each tuple is in the order of the table's `joints`."""

    index: int
    t_s: float = Field(description="Seconds since the episode's `t_start`.")
    commanded: tuple[float | None, ...]
    commanded_kind: tuple[ValueKind, ...]
    observed: tuple[float | None, ...]
    observed_kind: tuple[ValueKind, ...]
    observed_age_s: tuple[float | None, ...] = Field(
        description="How old each observed value was at the frame time."
    )


class FrameTable(Contract):
    """Joint positions for one episode at a fixed rate, commanded and observed side by side."""

    episode_id: UUID
    rate_hz: float
    unit: Unit
    joints: tuple[JointName, ...]
    frames: tuple[Frame, ...]
