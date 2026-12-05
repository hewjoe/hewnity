"""Turn `joint.move` targets into the one trajectory point the controller interpolates to.

The trajectory has a single point with positions only, so the joint trajectory controller
interpolates linearly from where the joints are now. The joint with the farthest to go
moves at the chosen speed; the others move slower and all arrive together.
"""

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class MovePlan:
    """One trajectory point: where each joint goes and how long the move takes."""

    joints: tuple[str, ...]
    positions: tuple[float, ...]
    duration: float  # seconds from the start of the move to arrival


def choose_speed(
    requested: float | None, default: float, joint_limits: Mapping[str, float]
) -> float:
    """The speed cap in radians per second: the request or the default, under every joint's cap."""
    return min(default if requested is None else requested, *joint_limits.values())


def plan_move(targets: Mapping[str, float], current: Mapping[str, float], speed: float) -> MovePlan:
    """Plan a move from the current positions to the targets at no more than `speed`."""
    if speed <= 0:
        raise ValueError("speed must be positive")
    farthest = max(abs(target - current[name]) for name, target in targets.items())
    return MovePlan(
        joints=tuple(targets),
        positions=tuple(targets.values()),
        duration=farthest / speed,
    )
