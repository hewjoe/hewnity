"""What the status handler returns: the provider's state plus the supervisor's own."""

from hewnity_contracts import (
    ArmState,
    AssemblyName,
    Contract,
    JointName,
    Observation,
    PrincipalId,
    ProviderInfo,
)
from pydantic import AwareDatetime, Field

from .grants import Grant


class AssemblyView(Contract):
    """One assembly, as the provider reports it and as the supervisor will treat it."""

    name: AssemblyName
    arm_state: ArmState = Field(description="What the provider reports.")
    joints: tuple[JointName, ...]
    armed_by: PrincipalId | None = Field(
        default=None,
        description=(
            "The operator who armed it through the supervisor. `None` means the supervisor"
            " refuses motion on it, whatever the provider reports."
        ),
    )
    armed_at: AwareDatetime | None = None
    disarms_at: AwareDatetime | None = Field(
        default=None,
        description="When the idle limit ends the arming. `None` while it is in use.",
    )
    owner: PrincipalId | None = Field(
        default=None, description="The principal with an unfinished operation on it."
    )
    note: str = Field(default="", description="Why the supervisor's arming ended, if it did.")


class SupervisorStatus(Contract):
    at: AwareDatetime = Field(description="When this was read. Ages are measured from here.")
    provider: ProviderInfo
    connected: bool
    session_id: str | None
    assemblies: tuple[AssemblyView, ...]
    observations: tuple[Observation, ...]
    grants: tuple[Grant, ...] = Field(description="The grants that are live now.")
