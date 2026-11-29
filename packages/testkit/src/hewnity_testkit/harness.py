"""What the conformance scenarios need from the provider under test."""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from hewnity_contracts import Provider

from .clock import ManualClock
from .fake import FakeJoint, FakeProvider


@dataclass(frozen=True)
class HarnessJoint:
    """A joint the scenarios may move, with the limits the provider enforces."""

    name: str
    lower: float
    upper: float


class ProviderHarness(ABC):
    """Wraps one provider so the same scenarios can drive any implementation.

    A harness for a real-time provider implements `advance` by waiting. A harness
    that cannot inject faults leaves `supports_faults` false and those scenarios skip.
    """

    supports_faults: bool = False

    @property
    @abstractmethod
    def provider(self) -> Provider: ...

    @property
    @abstractmethod
    def joints(self) -> Sequence[HarnessJoint]:
        """At least two joints in one assembly, listed first, then any others."""

    @abstractmethod
    def now(self) -> datetime:
        """The time the provider compares validity windows against."""

    @abstractmethod
    async def advance(self, seconds: float) -> None:
        """Let this much time pass for the provider."""

    async def disconnect(self) -> None:
        raise NotImplementedError("this harness cannot inject faults")

    async def reconnect(self) -> None:
        raise NotImplementedError("this harness cannot inject faults")

    async def stall(self, joint: str) -> None:
        raise NotImplementedError("this harness cannot inject faults")


DEFAULT_JOINTS: tuple[FakeJoint, ...] = (
    FakeJoint(name="head.rothead", lower=-1.0, upper=1.0),
    FakeJoint(name="head.neck", lower=-1.2, upper=1.2),
    FakeJoint(name="leftArm.bicep", lower=0.0, upper=1.5),
)


class FakeHarness(ProviderHarness):
    """Drives the fake provider on a manual clock."""

    supports_faults = True

    def __init__(
        self, *, robot_id: str = "test-robot", joints: Sequence[FakeJoint] = DEFAULT_JOINTS
    ) -> None:
        self._clock = ManualClock()
        self._fake_joints = tuple(joints)
        self._fake = FakeProvider(robot_id=robot_id, joints=self._fake_joints, clock=self._clock)

    @property
    def provider(self) -> Provider:
        return self._fake

    @property
    def fake(self) -> FakeProvider:
        return self._fake

    @property
    def clock(self) -> ManualClock:
        return self._clock

    @property
    def joints(self) -> Sequence[HarnessJoint]:
        return tuple(HarnessJoint(j.name, j.lower, j.upper) for j in self._fake_joints)

    def now(self) -> datetime:
        return self._clock.now()

    async def advance(self, seconds: float) -> None:
        await self._fake.advance(seconds)

    async def disconnect(self) -> None:
        await self._fake.disconnect()

    async def reconnect(self) -> None:
        await self._fake.reconnect()

    async def stall(self, joint: str) -> None:
        await self._fake.stall(joint)
