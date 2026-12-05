"""The supervisor: the one set of handlers every surface calls (HEW-ADR-0006).

It wraps one provider. Each handler takes the calling principal, applies the same
authorization and ownership rules whatever the surface, and writes what it decided
to the operation record. The provider stays the authority on limits, on whether a
joint is busy, and on what happened; the supervisor only ever adds refusals.

The handlers are here. What they rely on is beside them:

- `authz`: who may do what.
- `checks`: the checks a request passes before dispatch, in order.
- `envelope`: building the request around what a caller asked for.
- `arming`: what the supervisor counts as armed.
- `tracking`: following dispatched operations, and who owns an assembly meanwhile.
- `journal`: writing decisions and events to the store, and logging them.

Who armed an assembly, and every grant, are held in memory only. That is deliberate:
a new supervisor commands nothing until an operator arms again, and resumes nothing
it finds unfinished in its store (ground rule 1).
"""

import logging
from collections.abc import AsyncIterator, Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID, uuid4

from hewnity_contracts import (
    ArmState,
    AssemblyName,
    AssemblyStatus,
    Contract,
    ErrorCode,
    OperationEvent,
    OperationState,
    PrincipalId,
    Provider,
    ProviderError,
    ProviderStatus,
)
from pydantic import TypeAdapter, ValidationError

from . import authz
from .arming import ArmingLedger
from .checks import check_request
from .clock import Clock
from .envelope import build_request
from .errors import InvalidRequest, SupervisorError, problems
from .grants import Grant
from .journal import Journal
from .logs import about, say
from .principals import SUPERVISOR_PRINCIPAL, Caller
from .record import Check, EventSource, OperationRecord, Step
from .status import AssemblyView, SupervisorStatus
from .store import OperationStore
from .tracking import Live, Tracker

_ASSEMBLY_NAME: TypeAdapter[str] = TypeAdapter(AssemblyName)
_PRINCIPAL_ID: TypeAdapter[str] = TypeAdapter(PrincipalId)


@dataclass(frozen=True)
class SupervisorPolicy:
    """The defaults the host process chooses when it builds a supervisor.

    No handler reads a policy value from a caller, so no principal can change one.
    """

    # An armed assembly with no operation on it for this long is disarmed. `None` turns it off.
    idle_disarm_after: timedelta | None = timedelta(minutes=10)
    # How long a request stays valid when its caller names no window.
    default_validity: timedelta = timedelta(seconds=5)

    def __post_init__(self) -> None:
        if self.idle_disarm_after is not None and self.idle_disarm_after <= timedelta(0):
            raise ValueError("idle_disarm_after must be positive, or None")
        if self.default_validity <= timedelta(0):
            raise ValueError("default_validity must be positive")


class Supervisor:
    """Authorizes, dispatches, and records operations for one provider.

    Build one per provider, in the process that hosts the surfaces. It takes the store
    that holds its records and the clock it stamps them with. Building it sends nothing
    to the provider; it only closes, as `outcome_unknown`, whatever an earlier process
    left unfinished in the store. It belongs to one event loop and is not thread-safe.
    """

    def __init__(
        self,
        provider: Provider,
        store: OperationStore,
        clock: Clock,
        *,
        policy: SupervisorPolicy | None = None,
        new_id: Callable[[], UUID] = uuid4,
    ) -> None:
        self._provider = provider
        self._clock = clock
        self._policy = policy or SupervisorPolicy()
        self._new_id = new_id
        self._grants: dict[str, Grant] = {}
        self._arming = ArmingLedger()
        self._journal = Journal(store, clock)
        self._tracker = Tracker(provider, self._journal, clock, self._ended)
        self._journal.close_unfinished()

    # Reading

    async def status(self, caller: Caller) -> SupervisorStatus:
        """Fresh state: arming, ownership, live grants, and every value with its kind."""
        provider_status = await self._housekeep()
        observations = await self._provider.observe()
        now = self._clock.now()
        say(logging.DEBUG, "status read", principal=caller.principal, surface=caller.surface)
        return SupervisorStatus(
            at=now,
            provider=self._provider.info,
            connected=provider_status.connected,
            session_id=provider_status.session_id,
            assemblies=tuple(self._view(assembly) for assembly in provider_status.assemblies),
            observations=tuple(observations),
            grants=tuple(grant for grant in self._grants.values() if grant.active(now)),
        )

    async def record(self, caller: Caller, operation_id: UUID) -> OperationRecord:
        """The record of one operation, brought up to date with the provider first."""
        self._journal.require(operation_id)
        await self._tracker.sync(operation_id)
        record = self._journal.require(operation_id)
        say(
            logging.DEBUG,
            "record read",
            principal=caller.principal,
            surface=caller.surface,
            **about(record.request),
        )
        return record

    def follow(self, caller: Caller, operation_id: UUID) -> AsyncIterator[OperationEvent]:
        """Every event of one operation, from the first, ending after its terminal event."""
        request = self._journal.require(operation_id).request
        say(
            logging.DEBUG,
            "events followed",
            principal=caller.principal,
            surface=caller.surface,
            **about(request),
        )
        return self._tracker.follow(operation_id)

    # Arming

    async def arm(self, caller: Caller, assembly: str) -> AssemblyView:
        """Arm one assembly. Only an operator may."""
        assembly = self._named(_ASSEMBLY_NAME, assembly, "assembly", caller)
        self._require_authority(authz.may_arm(caller.principal), "arm", caller, assembly=assembly)
        try:
            await self._provider.arm(assembly)
        except ProviderError as error:
            raise SupervisorError(error.code, error.message) from error
        status = await self._provider.status()
        reported = _find(status, assembly)
        if (
            status.session_id is None
            or reported is None
            or reported.arm_state is not ArmState.ARMED
        ):
            raise SupervisorError(
                ErrorCode.PROVIDER_UNAVAILABLE, f"the provider does not report {assembly} armed"
            )
        self._arming.arm(assembly, caller.principal, self._clock.now(), status.session_id)
        say(
            logging.INFO,
            "armed",
            assembly=assembly,
            principal=caller.principal,
            surface=caller.surface,
        )
        return self._view(reported)

    async def disarm(self, caller: Caller, assembly: str) -> AssemblyView:
        """Disarm one assembly. Only an operator may. It always reaches the provider."""
        assembly = self._named(_ASSEMBLY_NAME, assembly, "assembly", caller)
        self._require_authority(
            authz.may_disarm(caller.principal), "disarm", caller, assembly=assembly
        )
        # The supervisor stops dispatching to it first, whatever the provider then says.
        self._arming.end(assembly, f"disarmed by {caller.principal}")
        try:
            await self._provider.disarm(assembly)
        except ProviderError as error:
            if error.code is ErrorCode.UNKNOWN_TARGET:
                self._arming.forget(assembly)
            raise SupervisorError(error.code, error.message) from error
        say(
            logging.INFO,
            "disarmed",
            assembly=assembly,
            principal=caller.principal,
            surface=caller.surface,
        )
        status = await self._housekeep()
        reported = _find(status, assembly)
        if reported is None:
            raise SupervisorError(ErrorCode.UNKNOWN_TARGET, f"no assembly named {assembly}")
        return self._view(reported)

    # Grants

    async def grant(
        self,
        caller: Caller,
        *,
        grantee: str,
        assemblies: Iterable[str],
        max_speed: float,
        valid_for: timedelta,
    ) -> Grant:
        """Let `grantee` move these assemblies, up to this speed, for this long.

        Only an operator may. It replaces any grant the grantee already holds, so a
        grantee has one grant at a time and its scope is always what an operator last set.
        """
        grantee = self._named(_PRINCIPAL_ID, grantee, "grantee", caller)
        self._require_authority(authz.may_grant(caller.principal), "grant", caller, grantee=grantee)
        wanted = sorted({self._named(_ASSEMBLY_NAME, a, "assembly", caller) for a in assemblies})
        status = await self._provider.status()
        unknown = sorted(set(wanted) - {assembly.name for assembly in status.assemblies})
        if unknown:
            raise SupervisorError(
                ErrorCode.UNKNOWN_TARGET, f"no assembly named {', '.join(unknown)}"
            )
        now = self._clock.now()
        try:
            grant = Grant(
                grant_id=self._new_id(),
                grantee=grantee,
                granted_by=caller.principal,
                assemblies=tuple(wanted),
                max_speed=max_speed,
                issued_at=now,
                expires_at=now + valid_for,
            )
        except ValidationError as error:
            raise self._invalid(caller, problems(error)) from error
        self._grants[grant.grantee] = grant
        say(
            logging.INFO,
            "grant issued",
            grant_id=str(grant.grant_id),
            grantee=grant.grantee,
            principal=caller.principal,
            surface=caller.surface,
            assemblies=",".join(grant.assemblies),
            max_speed=grant.max_speed,
            expires_at=grant.expires_at.isoformat(),
        )
        return grant

    async def revoke(self, caller: Caller, grantee: str) -> Grant | None:
        """End a grantee's grant now. Only an operator may. Returns the grant that ended.

        A grant gates dispatch: revoking it stops new operations, not one already
        running. To stop that one, cancel it or disarm.
        """
        grantee = self._named(_PRINCIPAL_ID, grantee, "grantee", caller)
        self._require_authority(
            authz.may_grant(caller.principal), "revoke", caller, grantee=grantee
        )
        grant = self._grants.pop(grantee, None)
        if grant is not None:
            say(
                logging.INFO,
                "grant revoked",
                grant_id=str(grant.grant_id),
                grantee=grantee,
                principal=caller.principal,
                surface=caller.surface,
            )
        return grant

    # Operations

    async def submit(
        self,
        caller: Caller,
        capability: str,
        args: Mapping[str, object] | Contract,
        *,
        valid_for: timedelta | None = None,
        task: str = "",
        trace_id: str | None = None,
    ) -> OperationRecord:
        """Build the envelope, check the request, and dispatch it if every check passes.

        The result is the operation's record after its first event. A refusal is not
        raised: it is a `rejected` operation, recorded like any other, that the provider
        never saw. `InvalidRequest` is raised only for input that is not a request.
        """
        if self._tracker.closed:
            raise RuntimeError("the supervisor is closed")
        status = await self._housekeep()
        now = self._clock.now()
        grant = self._grants.get(caller.principal)
        try:
            request, capped = build_request(
                principal=caller.principal,
                robot_id=self._provider.info.robot_id,
                capability=capability,
                args=args,
                valid_for=self._policy.default_validity if valid_for is None else valid_for,
                task=task,
                trace_id=trace_id,
                grant=grant,
                now=now,
                new_id=self._new_id,
            )
        except InvalidRequest as error:
            raise self._invalid(caller, str(error)) from error
        operation_id = request.operation_id

        # Nothing below awaits until the dispatch, so two requests cannot both pass the
        # ownership check: the first one has claimed its assemblies before the second looks.
        self._journal.begin(request)
        self._journal.decide(request, Step.REQUESTED, caller, note=capped)
        verdict = check_request(request, grant, status, self._arming, self._tracker.owner, now)
        if verdict.refusal is not None:
            self._journal.decide(
                request, Step.REFUSED, checks=verdict.checks, grant=grant, error=verdict.refusal
            )
            rejected = OperationEvent(
                operation_id=operation_id,
                state=OperationState.REJECTED,
                at=now,
                error=verdict.refusal,
                message=verdict.checks[-1].detail,
            )
            self._journal.report(request, rejected, EventSource.SUPERVISOR)
            return self._journal.require(operation_id)

        live = self._tracker.claim(request, verdict.assemblies)
        try:
            self._journal.decide(request, Step.VALIDATED, checks=verdict.checks, grant=grant)
            info = self._provider.info
            # Written before the provider is called: the record must never say less than
            # what may have reached an actuator.
            self._journal.decide(request, Step.DISPATCHED, note=f"{info.id}@{info.version}")
        except BaseException:
            # The record could not be written, so nothing is sent and the claim is dropped.
            self._tracker.release(live)
            raise
        await self._tracker.dispatch(live)
        if live.accepted:
            self._arming.touch(live.assemblies, now)
        return self._journal.require(operation_id)

    async def cancel(self, caller: Caller, operation_id: UUID) -> OperationRecord:
        """Ask for an operation to stop. An operator may cancel any; others only their own.

        Cancel is a request. Confirmation arrives later as a `cancelled` event.
        """
        request = self._journal.require(operation_id).request
        check = authz.may_cancel(caller.principal, request.principal)
        if not check.ok:
            self._journal.decide(
                request,
                Step.CANCEL_REFUSED,
                caller,
                checks=(check,),
                error=ErrorCode.UNAUTHORIZED,
            )
            raise SupervisorError(ErrorCode.UNAUTHORIZED, check.detail)

        await self._tracker.answered(operation_id)
        await self._tracker.sync(operation_id)
        last = self._journal.require(operation_id).last_event
        if last is not None and last.terminal:
            ended = f"nothing to cancel: it had already ended as {last.state.value}"
            self._journal.decide(request, Step.CANCEL, caller, checks=(check,), note=ended)
            return self._journal.require(operation_id)

        self._journal.decide(request, Step.CANCEL, caller, checks=(check,))
        try:
            await self._provider.cancel(operation_id)
        except ProviderError as error:
            raise SupervisorError(error.code, error.message) from error
        await self._tracker.sync(operation_id)
        return self._journal.require(operation_id)

    # Housekeeping

    async def tick(self) -> None:
        """Bring records up to date and disarm what has idled out.

        Every deciding handler does this first, so the rules hold with no timer. A host
        that wants an idle assembly disarmed on time, with nobody calling, runs this on one.
        """
        await self._housekeep()

    async def aclose(self) -> None:
        """Stop following operations. Unfinished ones stay unfinished in the store."""
        await self._tracker.aclose()

    # Internals

    async def _housekeep(self) -> ProviderStatus:
        await self._tracker.sync_all()
        status = await self._provider.status()
        self._arming.drop_stale(status)
        if await self._disarm_idle():
            status = await self._provider.status()
        return status

    async def _disarm_idle(self) -> bool:
        limit = self._policy.idle_disarm_after
        if limit is None:
            return False
        idle = self._arming.idle(self._clock.now(), limit, self._in_use)
        for assembly in idle:
            # Ended here first: from this line on the supervisor refuses motion on it,
            # whether or not the provider then takes the disarm.
            self._arming.end(assembly, f"its arming expired after {limit.total_seconds():g} s idle")
            try:
                await self._provider.disarm(assembly)
            except ProviderError as error:
                say(
                    logging.WARNING,
                    "idle disarm failed",
                    assembly=assembly,
                    error=error.code.value,
                    principal=SUPERVISOR_PRINCIPAL,
                )
        return bool(idle)

    def _in_use(self, assembly: str) -> bool:
        return self._tracker.owner(assembly) is not None

    def _ended(self, live: Live, last: OperationEvent) -> None:
        """What the end of an operation means for the arming of the assemblies it held."""
        if last.state is OperationState.OUTCOME_UNKNOWN:
            # Nobody knows where these assemblies were left. An operator arms again.
            for assembly in live.assemblies:
                self._arming.end(assembly, "an operation on it ended with an unknown outcome")
        elif live.accepted:
            # Only an operation the provider took on counts as use. A refused request
            # must not keep an idle assembly armed. The provider's clock may run ahead of
            # this one, and must not push the idle limit into the future.
            self._arming.touch(live.assemblies, min(last.at, self._clock.now()))

    def _view(self, reported: AssemblyStatus) -> AssemblyView:
        arming = self._arming.get(reported.name)
        owner = self._tracker.owner(reported.name)
        limit = self._policy.idle_disarm_after
        disarms_at = None
        if arming is not None and limit is not None and owner is None:
            disarms_at = arming.last_activity + limit
        return AssemblyView(
            name=reported.name,
            arm_state=reported.arm_state,
            joints=reported.joints,
            armed_by=None if arming is None else arming.by,
            armed_at=None if arming is None else arming.at,
            disarms_at=disarms_at,
            owner=owner,
            note=self._arming.why_ended(reported.name) or "",
        )

    def _require_authority(
        self, check: Check, action: str, caller: Caller, **fields: object
    ) -> None:
        if check.ok:
            return
        say(
            logging.WARNING,
            f"{action} refused",
            error=ErrorCode.UNAUTHORIZED.value,
            principal=caller.principal,
            surface=caller.surface,
            **fields,
        )
        raise SupervisorError(ErrorCode.UNAUTHORIZED, check.detail)

    def _invalid(self, caller: Caller, problem: str) -> InvalidRequest:
        say(logging.WARNING, "request invalid", principal=caller.principal, surface=caller.surface)
        return InvalidRequest(problem)

    def _named(self, names: TypeAdapter[str], value: str, what: str, caller: Caller) -> str:
        """Check an identifier a caller supplied before it is used or logged."""
        try:
            return names.validate_python(value)
        except ValidationError:
            raise self._invalid(caller, f"that is not a valid {what} name") from None


def _find(status: ProviderStatus, assembly: str) -> AssemblyStatus | None:
    for reported in status.assemblies:
        if reported.name == assembly:
            return reported
    return None
