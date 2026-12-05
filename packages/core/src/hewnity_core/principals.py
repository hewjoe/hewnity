"""Who is calling, and through which surface."""

from enum import StrEnum
from typing import Annotated, Final

from hewnity_contracts import Contract, PrincipalId
from pydantic import StringConstraints


class PrincipalKind(StrEnum):
    OPERATOR = "operator"  # a person with authority over the robot
    AGENT = "agent"  # a language-model agent; never holds motion authority of its own
    TELEOP = "teleop"  # a remote-control device
    SYSTEM = "system"  # a part of the platform acting for itself


def kind_of(principal: str) -> PrincipalKind:
    """Return the kind in a principal ID: `operator:joe` gives `operator`."""
    return PrincipalKind(principal.split(":", 1)[0])


# The principal the supervisor records for its own acts, such as an idle disarm.
SUPERVISOR_PRINCIPAL: Final = "system:supervisor"

# The adapter a call came through, such as `cli`, `api`, or `mcp`.
Surface = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,31}$")]


class Caller(Contract):
    """The authenticated principal behind a call, and the surface it used.

    The surface adapter builds this after it has authenticated the caller. Nothing a
    caller sends in a request can change it, so a request cannot name its own authority.
    """

    principal: PrincipalId
    surface: Surface

    @property
    def kind(self) -> PrincipalKind:
        return kind_of(self.principal)
