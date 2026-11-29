"""Identifier formats. One vocabulary for every lane."""

from typing import Annotated

from pydantic import StringConstraints

_WORD = r"[A-Za-z][A-Za-z0-9_]{0,62}"

# A stable robot instance, such as `inmoov-joe`. It namespaces topics, recordings, and metrics.
RobotId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{0,62}$")]

# A logical body part or module, such as `head` or `leftArm`.
AssemblyName = Annotated[str, StringConstraints(pattern=rf"^{_WORD}$")]

# `assembly.joint`, such as `head.rothead`. MyRobotLab joint names are kept as they are.
JointName = Annotated[str, StringConstraints(pattern=rf"^{_WORD}\.{_WORD}$")]

# A dotted lower-case operation name, such as `joint.move`.
CapabilityName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")]

# Who is asking, as `kind:name`: `operator:joe`, `agent:conversation`, `teleop:gamepad`.
PrincipalId = Annotated[
    str,
    StringConstraints(pattern=r"^(operator|agent|teleop|system):[a-z0-9][a-z0-9_-]{0,62}$"),
]


def assembly_of(joint: str) -> str:
    """Return the assembly a joint belongs to: `head.rothead` gives `head`."""
    return joint.split(".", 1)[0]
