"""Physical units. Contracts carry SI values; surfaces convert at the edge."""

import math
from enum import StrEnum


class Unit(StrEnum):
    RADIAN = "rad"
    RADIAN_PER_SECOND = "rad/s"
    METRE = "m"
    METRE_PER_SECOND = "m/s"
    SECOND = "s"
    VOLT = "V"
    AMPERE = "A"
    DEGREE_CELSIUS = "degC"
    RATIO = "1"
    BYTE = "By"
    COUNT = "count"


def deg_to_rad(degrees: float) -> float:
    """Convert degrees, as people type them, to the radians contracts carry."""
    return math.radians(degrees)


def rad_to_deg(radians: float) -> float:
    """Convert radians to degrees for display."""
    return math.degrees(radians)
