"""What the supervisor counts as armed.

The provider reports the hardware's state. The supervisor is stricter: it lets motion
through only on an assembly an operator armed through it, in the provider's current
session, that has not idled out. This ledger is that knowledge. It is kept in memory
only, so a restarted supervisor finds nothing armed (ground rule 1).
"""

import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from hewnity_contracts import ArmState, ProviderStatus

from .logs import say
from .principals import SUPERVISOR_PRINCIPAL


@dataclass
class Arming:
    """An operator armed this assembly through the supervisor, in this provider session."""

    by: str
    at: datetime
    session_id: str
    last_activity: datetime


class ArmingLedger:
    def __init__(self) -> None:
        self._armed: dict[str, Arming] = {}
        self._why_ended: dict[str, str] = {}

    def arm(self, assembly: str, by: str, at: datetime, session_id: str) -> None:
        self._armed[assembly] = Arming(by=by, at=at, session_id=session_id, last_activity=at)
        self._why_ended.pop(assembly, None)

    def end(self, assembly: str, why: str) -> None:
        """Forget that an operator armed this assembly. From here on, motion is refused."""
        self._why_ended[assembly] = why
        if self._armed.pop(assembly, None) is not None:
            say(logging.INFO, "arming ended", assembly=assembly, principal=SUPERVISOR_PRINCIPAL)

    def get(self, assembly: str) -> Arming | None:
        return self._armed.get(assembly)

    def why_ended(self, assembly: str) -> str | None:
        """Why the supervisor stopped counting this assembly as armed, if it did."""
        return self._why_ended.get(assembly)

    def forget(self, assembly: str) -> None:
        """Drop what is held about a name that turned out not to be an assembly."""
        self._armed.pop(assembly, None)
        self._why_ended.pop(assembly, None)

    def touch(self, assemblies: Iterable[str], at: datetime) -> None:
        """Note that these assemblies were in use at this time. It restarts the idle limit."""
        for assembly in assemblies:
            arming = self._armed.get(assembly)
            if arming is not None:
                arming.last_activity = max(arming.last_activity, at)

    def drop_stale(self, status: ProviderStatus) -> None:
        """End every arming the provider no longer backs."""
        armed = {a.name for a in status.assemblies if a.arm_state is ArmState.ARMED}
        for assembly, arming in tuple(self._armed.items()):
            if arming.session_id != status.session_id:
                self.end(assembly, "the provider session it was armed in has ended")
            elif assembly not in armed:
                self.end(assembly, "the provider reports it disarmed")

    def idle(self, now: datetime, limit: timedelta, in_use: Callable[[str], bool]) -> list[str]:
        """The armed assemblies that nothing has used for at least `limit`."""
        return [
            assembly
            for assembly, arming in self._armed.items()
            if not in_use(assembly) and now - arming.last_activity >= limit
        ]
