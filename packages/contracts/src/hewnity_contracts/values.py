"""Observed values and the kind of evidence behind them."""

from datetime import datetime, timedelta
from enum import StrEnum
from typing import Annotated, Self

from pydantic import AwareDatetime, FiniteFloat, StringConstraints, model_validator

from .base import Contract
from .units import Unit


class ValueKind(StrEnum):
    """What a value is. The same words appear in every surface and recording."""

    MEASURED = "measured"  # read from a sensor on real hardware
    COMMANDED = "commanded"  # what was sent; nothing confirms it happened
    ESTIMATED = "estimated"  # derived from a model or from other values
    SIMULATED = "simulated"  # produced by a fake, mock, or simulated target
    UNKNOWN = "unknown"  # no value is available


class Observation(Contract):
    """One timestamped value with its unit, kind, and source."""

    name: Annotated[str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9_.]*$")]
    value: FiniteFloat | None
    unit: Unit
    kind: ValueKind
    observed_at: AwareDatetime
    source: Annotated[str, StringConstraints(min_length=1)]

    @model_validator(mode="after")
    def _unknown_means_no_value(self) -> Self:
        if (self.value is None) != (self.kind is ValueKind.UNKNOWN):
            raise ValueError("value is None exactly when kind is 'unknown'")
        return self

    def age(self, now: datetime) -> timedelta:
        return now - self.observed_at

    def is_stale(self, now: datetime, max_age: timedelta) -> bool:
        """A value does not become current because someone read it recently."""
        return self.age(now) > max_age
