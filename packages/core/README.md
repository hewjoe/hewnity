# hewnity-core

The supervisor: the one set of handlers every surface will call to operate a robot. It wraps one provider, takes the calling principal on every call, builds the operation envelope, applies the authorization and ownership rules in code, and keeps a record of each operation that says who asked, what was checked, and what happened. It is a plain Python library with no network, no command line, and no ROS, and it depends only on `hewnity-contracts`. Decisions behind it: [HEW-ADR-0003](../../docs/decisions/0003-runtime-shape-and-integration-mechanism.md) and [HEW-ADR-0006](../../docs/decisions/0006-operator-and-agent-interfaces.md).

Status: version 0.1.0, written 2026-12-05, awaiting the owner's review. It has run only against the fake provider in `hewnity-testkit`. No surface calls it yet.

## Using it

```python
from hewnity_core import Caller, JsonlStore, Supervisor, SystemClock, format_timeline

supervisor = Supervisor(provider, JsonlStore("operations.jsonl"), SystemClock())
operator = Caller(principal="operator:joe", surface="cli")  # the surface builds this

await supervisor.arm(operator, "head")
record = await supervisor.submit(operator, "joint.move", {"targets": {"head.rothead": 0.35}})
async for event in supervisor.follow(operator, record.operation_id):
    ...
print(format_timeline(await supervisor.record(operator, record.operation_id)))
```

The handlers are `status`, `arm`, `disarm`, `grant`, `revoke`, `submit`, `cancel`, `record`, and `follow`. A refused `submit` is not an exception: it comes back as a `rejected` operation with a record, and the provider never sees it. Calls that are not operations (arm, disarm, grant, revoke, cancel) raise `SupervisorError` with a contract error code. The surface authenticates the caller and builds the `Caller`; nothing in a request can change it.

## Who may do what

The rules are in `authz.py`. No setting, profile, or request field changes them.

| Action | Operator | Agent, teleop, system |
|---|---|---|
| Read status, a record, or an operation's events | Yes | Yes |
| Arm, disarm | Yes | No |
| Issue or revoke a grant | Yes | No |
| Move | Yes | Only inside a grant an operator issued |
| Cancel | Any operation | Only its own |

## Choices made here that the sketches left open

Each is a default the owner can overturn in review.

| Question | Choice |
|---|---|
| What a grant contains | The grantee, the operator who issued it, the assemblies it covers, a speed ceiling in rad/s, and an expiry. All are required. A principal holds one grant at a time, and a new one replaces it. A grant covers `joint.move` only |
| How the speed ceiling holds | A request above the ceiling is rejected `unauthorized`. A request that names no speed gets the ceiling as its cap |
| When a grant ends | At its expiry, when an operator revokes it, and when the supervisor restarts. An operation cannot start after its grant has expired. A grant gates dispatch: its end does not stop an operation that is already running; cancel it or disarm |
| Whether arming expires | Yes. An armed assembly with no accepted operation on it for 10 minutes is disarmed (`SupervisorPolicy.idle_disarm_after`). The limit is applied on every call and by `tick()`. The library runs no timer, so a host that wants the disarm on time calls `tick()` on one |
| What counts as armed | An operator armed the assembly through this supervisor, in the provider's current session. After a restart, a reconnect, a disarm from elsewhere, or an operation whose outcome is unknown, the supervisor refuses motion on it until an operator arms again, whatever the provider reports |
| What owning an assembly means | The principal with an unfinished operation on an assembly owns it until that operation ends. Another principal's request that touches it is rejected `resource_busy` before dispatch, even for a joint the owner is not moving. Nothing preempts: an operator takes it back by cancelling or disarming. A principal is one writer across every surface it uses, and whether a joint is busy stays the provider's decision. An assembly with no unfinished operation has no owner |
| A request that names no validity window | It must start within 5 seconds (`SupervisorPolicy.default_validity`) |
| An operation unfinished when the process stops | The next supervisor to open the store reports it `outcome_unknown` and sends nothing to the provider |
| An operation the supervisor can no longer follow | The record ends as `outcome_unknown`. The supervisor does not try to stop the motion |
| A capability the supervisor cannot scope | `navigation.go_to` is rejected `unsupported` before dispatch, because the contracts do not say which assembly it uses |
| Operators | Equals. Any operator may disarm, cancel, grant, or revoke, whoever armed or granted |

## Records, the store, and logs

An `OperationRecord` holds the request, every event with who produced it (provider or supervisor), and the supervisor's decisions with their times: requested, validated or refused, dispatched, cancel, and lost track. `format_timeline` prints it in the form of `hewnity why` in [interface sketch 2](../../docs/planning/05-interface-sketches.md).

`MemoryStore` keeps records for the life of the process. `JsonlStore` appends each one to a JSON Lines file and reads the file back on opening. Who armed what, and every grant, are kept in memory only, so a restart leaves nothing armed and nothing granted.

Logs use the standard library, on the `hewnity_core` logger. Every line about an operation carries `operation_id` and `trace_id` as fields. Lines carry fixed words and identifiers only: never task text, arguments, or a provider's message.

## What a pass means

A pass establishes these rules against the fake provider only, on a manual clock. It says nothing about ROS 2 or hardware, and every value in the tests is simulated.

## Not here yet

The HTTP API, the command line, MCP tools, profile loading, limit checks that need a robot description, provider discovery, OpenTelemetry export, and metric emission.
