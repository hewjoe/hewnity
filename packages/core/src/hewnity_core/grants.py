"""Grants: the motion authority an operator lends to a principal that has none."""

from datetime import datetime
from typing import Annotated, Self
from uuid import UUID

from hewnity_contracts import AssemblyName, Contract, PrincipalId
from pydantic import AwareDatetime, Field, FiniteFloat, model_validator

from .principals import PrincipalKind, kind_of


class Grant(Contract):
    """What one operator lets one other principal move, how fast, and until when.

    Every field is required: there is no open-ended and no unlimited grant.
    """

    grant_id: UUID
    grantee: PrincipalId
    granted_by: PrincipalId
    assemblies: tuple[AssemblyName, ...] = Field(
        min_length=1, description="The assemblies the grantee may move, sorted, each once."
    )
    max_speed: Annotated[FiniteFloat, Field(gt=0)] = Field(
        description="Speed ceiling in radians per second."
    )
    issued_at: AwareDatetime
    expires_at: AwareDatetime

    @model_validator(mode="after")
    def _is_well_formed(self) -> Self:
        if kind_of(self.granted_by) is not PrincipalKind.OPERATOR:
            raise ValueError("only an operator issues a grant")
        if kind_of(self.grantee) is PrincipalKind.OPERATOR:
            raise ValueError("an operator needs no grant")
        if self.expires_at <= self.issued_at:
            raise ValueError("expires_at must be later than issued_at")
        if list(self.assemblies) != sorted(set(self.assemblies)):
            raise ValueError("assemblies are sorted and listed once each")
        return self

    def active(self, now: datetime) -> bool:
        return now < self.expires_at
