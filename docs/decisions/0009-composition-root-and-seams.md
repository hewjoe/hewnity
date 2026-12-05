# HEW-ADR-0009: Composition root and the seams between lanes

Date: 2026-12-05. Status: proposed; not yet accepted by the owner. If accepted, it amends [HEW-ADR-0005](0005-repository-layout-and-lanes.md) (one more package, one exception to rule 2, and where `up`, `down`, and `doctor` live) and narrows item 1 of [HEW-ADR-0006](0006-operator-and-agent-interfaces.md). Validation: nothing here is implemented.

## Context

HEW-ADR-0005 says packages depend on `contracts` and never import each other. That rule let the first three lanes (the supervisor, the ROS 2 provider, and the recorder) be built at the same time. It also leaves a question no accepted decision answers: **which code builds a running robot out of the lanes?**

To run `hewnity up inmoov-joe/head --target mock`, something must load and compose the profile, choose and construct a provider for the target, construct the supervisor around it, attach the recorder, and start the HTTP API. Each step belongs to a different lane, and no lane may import another.

Three related gaps follow from the same cause.

1. **`up`, `down`, and `doctor` are assigned to `profiles`**, but bringing a profile up means starting what `core`, `data`, and a provider own.
2. **HEW-ADR-0006 says the command line, the HTTP API, and the MCP server "call" the handlers in `core`.** An MCP server in the `agent` lane cannot call into `core` without importing it.
3. **Only one seam has a contract today**, the `Provider` interface. The others do not: what a composed profile looks like to a provider or a supervisor, how a provider is constructed, and how a recorder hears what the supervisor did.

The first three lanes each worked around the missing seams with a stand-in of their own:

| Lane | Stand-in |
|---|---|
| Supervisor (`core`) | Its own `Clock`, `Caller`, `Grant`, and record types. It has no hook a recorder could attach to, and it learns which assemblies a request uses by special-casing `joint.move` |
| ROS 2 provider | Its own `JointConfig` list, passed to a constructor that nothing discovers |
| Recorder (`data`) | A `ProviderInfo` as its only description of the robot, and `write_` methods that nothing calls. It cannot fill the profile revision, the calibration revision, or who granted a request |

## Decision

1. **One composition package, `packages/app`.** Its distribution is `hewnity` and its import name is `hewnity_app`. It is the only package that may import other lanes. It provides the `hewnity` console script.
2. **It holds wiring only.** It constructs objects from the lanes and connects them. Validation, policy, and state stay in the lanes. A rule that seems to belong in `app` belongs in a lane or in a contract.
3. **Nothing imports `app`.** The boundary check enforces both directions: `app` may import any lane, and no lane may import `app`.
4. **Every seam is a model or protocol in `contracts`.** Version 0.2.0 adds:

   | Seam | Contract | Produced by | Consumed by |
   |---|---|---|---|
   | A composed profile | `RobotDescription`: assemblies, joints, limits, speed ceilings, and the profile and calibration revisions | `profiles` | Providers, the supervisor, the recorder |
   | Constructing a provider | `ProviderFactory`: a description and a target in, a `Provider` out | Each provider lane | `app` |
   | Hearing what happened | `OperationObserver`: each request, decision, event, and batch of observations | The supervisor | The recorder |
   | Operating a robot from another process | The HTTP API's request and response models | `core` | The command line, the MCP server, the UI |

5. **Entry points are used for providers and nothing else.** A provider may need an environment the rest does not, such as ROS 2, so `app` must be able to start without importing it. `app` finds a `ProviderFactory` by target under the entry-point group `hewnity.providers` (HEW-ADR-0003, item 5). Every other lane is imported directly.
6. **Surfaces in other processes speak HTTP.** The command line's operating commands, the UI, and the MCP server are clients of the HTTP API. Only the process that `app` starts holds a supervisor. This replaces "call" in HEW-ADR-0006, item 1; the rule that every surface goes through the same handlers is unchanged.
7. **`up`, `down`, and `doctor` move to `app`**, because bringing a profile up is the act of composition. `profiles` keeps loading, composing, and validating manifests.
8. **A lane may export a command group.** `app` mounts each one under `hewnity`: operating commands from `core`, recording commands from `data`, manifest commands from `profiles`.
9. **`app` changes serially**, like `contracts`. A change there is its own pull request.

## Alternatives

| Alternative | Why not | Adopt when |
|---|---|---|
| Entry points for every seam | No package imports another, but the wiring becomes invisible, types are lost at each seam, and mistakes appear only at run time. It grows into the plugin framework HEW-ADR-0003 declined | A third party ships a recorder or a surface |
| `core` imports the other lanes | No new package, but `core` becomes a hub that every lane's change can break, and lanes stop being testable alone | Never, while lanes run in parallel |
| Each lane is its own process, connected over HTTP | Strong isolation, but several more processes on a small robot computer and a network protocol at every seam | A lane must run on another host |

## Consequences

- The next serial steps are contracts 0.2.0, then `app` with the first whole-system test: the golden path against the fake target.
- The `agent` and `ui` lanes can start as soon as the HTTP API's models exist, without waiting for the server.
- The whole-system tests live in `app`. A lane's own tests still prove only that lane.
- `app` is small but touched by every new seam, so it is a place where pull requests queue.
- The supervisor and the ROS 2 provider run in one process inside the ROS environment (HEW-ADR-0003, item 6), so `app` must be installable there as well as in the plain environment.

## To verify

1. `app` starts against the fake target in an environment with no ROS installation, with the ROS 2 provider package installed but never imported.
2. The same `app` starts against the mock target inside the pixi environment.

## Revisit

Revisit if `app` accumulates logic that is not wiring, or if a seam in the table turns out to need more than one consumer-specific shape.
