"""What may be written: the metric catalog, the privacy rule, and the value-kind rule.

An `Observation` names itself freely (`head.rothead.position`), while the catalog names
metrics (`joint.position.observed`) and labels them with a joint. Nothing in the contracts
connects the two, so this module holds the mapping:

- `<assembly>.<joint>.<quantity>` is the joint metric for that quantity, labelled with
  the joint. The quantities are `position`, `velocity`, `current`, and `temperature`.
- A name that is itself a catalog metric with no label beyond the robot is that metric.
- Every other name is uncatalogued.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from hewnity_contracts import (
    VIRTUAL_TARGETS,
    JointName,
    MetricSpec,
    Observation,
    PrivacyClass,
    Target,
    Tier,
    ValueKind,
)
from pydantic import TypeAdapter, ValidationError

from .models import RefusalReason

_JOINT_QUANTITIES: Mapping[str, str] = MappingProxyType(
    {
        "position": "joint.position.observed",
        "velocity": "joint.velocity.observed",
        "current": "joint.current",
        "temperature": "joint.temperature",
    }
)
_JOINT_LABEL = "joint"
_ROBOT_LABEL = "robot_id"
_JOINT_NAME: TypeAdapter[str] = TypeAdapter(JointName)


@dataclass(frozen=True)
class Placement:
    """Where an observation is recorded: its catalog metric, and its joint if it has one."""

    metric: MetricSpec
    joint: str | None


def claims_measurement(target: Target, kind: ValueKind | None) -> bool:
    """Say whether a value kind claims a hardware measurement on a target with no hardware."""
    return kind is ValueKind.MEASURED and target in VIRTUAL_TARGETS


def _is_joint(name: str) -> bool:
    try:
        _JOINT_NAME.validate_python(name)
    except ValidationError:
        return False
    return True


class Gate:
    """Decides, for one recording, whether an observation is written and where."""

    def __init__(self, catalog: Iterable[MetricSpec], target: Target, *, allow_media: bool) -> None:
        self._catalog = {metric.name: metric for metric in catalog}
        self._target = target
        self._allow_media = allow_media
        self._placements: dict[str, Placement | None] = {}

    def decide(self, observation: Observation) -> Placement | RefusalReason:
        placement = self._place(observation.name)
        if placement is None:
            return RefusalReason.UNCATALOGUED
        metric = placement.metric
        personal = metric.tier is Tier.MEDIA or metric.privacy is PrivacyClass.PERSONAL
        if personal and not self._allow_media:
            return RefusalReason.MEDIA_NOT_ALLOWED
        if observation.unit is not metric.unit:
            return RefusalReason.UNIT_MISMATCH
        if claims_measurement(self._target, observation.kind):
            return RefusalReason.MEASURED_ON_VIRTUAL_TARGET
        return placement

    def _place(self, name: str) -> Placement | None:
        if name not in self._placements:
            self._placements[name] = self._resolve(name)
        return self._placements[name]

    def _resolve(self, name: str) -> Placement | None:
        exact = self._catalog.get(name)
        if exact is not None and set(exact.labels) <= {_ROBOT_LABEL}:
            return Placement(exact, None)
        joint, _, quantity = name.rpartition(".")
        metric = self._catalog.get(_JOINT_QUANTITIES.get(quantity, ""))
        if metric is not None and _JOINT_LABEL in metric.labels and _is_joint(joint):
            return Placement(metric, joint)
        return None
