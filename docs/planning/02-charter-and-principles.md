# Charter and principles

Date: 2026-11-08. Updated: 2026-11-09 and 2026-11-28. Status: confirmed owner direction with proposed engineering principles and acceptance targets.

## Purpose

Hewnity should make it practical to build, operate, understand, and improve several kinds of personal robots through a coherent set of interfaces and operating practices.

**Think big:** design for an InMoov, Spot Micro, small indoor rovers, and RC cars on private land.

**Start small:** make one InMoov part reliable and understandable end to end.

**Scale fast:** reuse demonstrated contracts, tests, and tools when adding the next capability or robot. Measure scale by the effort to add and maintain useful behavior, not by the number of services deployed.

These robot families, the first priority, and `hewnity` as the destination for new work were confirmed by the owner on 2026-11-08. Learning and intuitive interaction are also documented in the earlier [memory vision](../../../inmoov-memory/knowledge/wiki/overview/vision.md); retain them as proposed values for the broader platform.

On 2026-11-09, the owner confirmed **ROS 2 compatibility and heavy early reuse of ROS 2 as a first-class integration**, with room for MyRobotLab and custom capability providers. Custom work may be justified by performance, functionality, or a desire to experiment. Incremental upgrades should preserve ongoing use and validation with minimal interruption. [HEW-ADR-0001](../decisions/0001-ros2-first-integration.md) records this direction.

On 2026-11-28, the owner approved [HEW-ADR-0002](../decisions/0002-development-model-and-priorities.md): build from the outside in, make every surface AI-native, run software lanes in parallel, record by default, and use Python by default with TypeScript on Node for front ends and Rust for low-level components. [HEW-ADR-0003](../decisions/0003-runtime-shape-and-integration-mechanism.md) settles the integration mechanism.

## People and outcomes

| Person | Outcome the platform should support |
|---|---|
| Owner/builder | Add hardware and behaviors incrementally; understand why an action succeeded or failed; recover without rebuilding the system |
| Operator | See what is available, armed, stale, or faulty; control only the intended robot; cancel work and reach the physical stop |
| Household member or visitor | Understand when sensing/recording is active, control whether they are remembered, and avoid unwanted disclosure |
| Future contributor | Install a virtual robot, run examples, and add a backend from documented contracts |

Support other builders eventually, but do not make a public plugin ecosystem, fleet service, or polished installer a prerequisite for the first working part.

## Scope

The shared platform should provide consistent robot identity, configuration validation, capability discovery, operational views, access control, action lifecycle, and observability. Reuse and map the underlying platform's mechanisms where practical, with explicit ownership of each responsibility. Hewnity's candidate differentiators are the combined operator experience, calibration/configuration workflows, supervision, diagnostics, and embodied interaction across capabilities.

The first release slice covers one selected InMoov part, a real ROS 2 integration exercised against a virtual or simulated target, one validated hardware path, a small command interface, and documented recovery. The physical path may reuse ROS 2 components, integrate MyRobotLab, or need a focused driver; its selection follows the actual hardware. Later work can add richer simulation, gestures, household interaction, locomotion, and navigation.

The initial plan excludes public-road or full-size vehicle autonomy, unsupervised interaction near people, a complete MyRobotLab feature clone, a new general-purpose middleware, and fleet orchestration. Existing functionality can remain available through integrations; adopting Hewnity does not require porting every feature or retiring the working platform.

## Values translated into engineering rules

| ID | Value or principle | Observable consequence |
|---|---|---|
| HEW-P1 | Human control | Local stop and recovery remain available when an agent, network, or UI fails. An agent cannot expand its own motion authority. |
| HEW-P2 | Honesty about knowledge | Measured, commanded, estimated, simulated, stale, and unknown state remain distinguishable in APIs and UI. |
| HEW-P3 | Local resilience | Basic status, authorized manual operation, and fault handling have no cloud or memory-service dependency. |
| HEW-P4 | Privacy and consent | Durable personal memory and external disclosure require explicit policy; recognition is never authentication. |
| HEW-P5 | Learning and inspectability | An action can be traced through validation, dispatch, feedback, and result without reading every subsystem's source. |
| HEW-P6 | Small changes with evidence | Each milestone demonstrates a user outcome and its failure behavior. New services and languages need a concrete reason. |
| HEW-P7 | Reuse across different robots | Shared lifecycle and state semantics coexist with robot-specific capabilities. A rover is not forced into an InMoov joint API. |
| HEW-P8 | Replaceable dependencies | Domain contracts describe user intent and physical meaning; provider protocols and transport details live in adapters. |
| HEW-P9 | Recoverability | Reconnect, restart, and rollback have explicit behavior; pending movement is never silently replayed. |
| HEW-P10 | Evidence before assurance | Simulation results, library claims, and desired timing budgets are labeled by what was actually tested. |
| HEW-P11 | Integrate before rebuilding | ROS 2 is a first-class starting point; reuse useful platform capabilities and concentrate new work on Hewnity's differentiators. |
| HEW-P12 | Freedom to experiment | Custom capabilities can explore an idea without a prior performance win; isolated experiments use the same explicit contracts and validation path. |
| HEW-P13 | Continuity during evolution | Keep a validated provider and baseline available while evaluating replacements; change one capability at a controlled boundary and retain rollback. |

When values conflict, prioritize containment of physical faults and privacy boundaries, then reliable operation and diagnosability, then development convenience and feature breadth. Any exception should state the affected use case, limit, owner, and validation plan.

## Design goals and measures

These are proposed acceptance targets, not measured results. Hardware-specific timing and operating limits must be filled in for the selected part before powered testing.

| ID | Goal | Evidence |
|---|---|---|
| HEW-G1 | Reliable part control | Bounded moves, cancellation, fault handling, and recovery pass the selected part's acceptance scenarios. Acknowledgment is distinct from motion completion. |
| HEW-G2 | Predictable startup and reconnect | Startup is disarmed; no old motion resumes after any injected disconnect or process restart. |
| HEW-G3 | Useful offline operation | Status and the validated manual-control path work with internet and memory services unavailable. |
| HEW-G4 | Reproducible configuration | An invalid config produces a diagnostic before enabling output; a known-good revision can be restored; no load operation silently rewrites it. |
| HEW-G5 | Explainable behavior | Every command has an ID, requesting principal, target robot, result/rejection reason, and config/backend revision. Sensitive payloads are excluded by default. |
| HEW-G6 | Extensibility with evidence | A virtual mobile capability uses common lifecycle, authorization, and observation contracts without changes to the InMoov driver or a mandatory joint model. |
| HEW-G7 | Sustainable operation | Record target-host CPU/RAM, startup/recovery time, command latency distributions, and time to diagnose injected failures. Choose budgets after an initial baseline. |
| HEW-G8 | Accountable memory | Synthetic tests cover consent, all-recipient disclosure, egress, and forgetting before personal data is ingested. |
| HEW-G9 | Demonstrated ROS 2 compatibility | The first software slice exercises a real ROS 2 integration, recording supported interfaces, package versions, result mapping, cancellation, and failure behavior. |
| HEW-G10 | Incremental replacement | A candidate provider passes the shared scenarios; controlled handover and rollback preserve client-facing meaning and prevent simultaneous physical writers. |

For physical control, the specification must define command expiration, maximum command age, watchdog timeout, stopping behavior, stopping time/distance where relevant, and acceptable measurement uncertainty. A desired 50 or 100 Hz update rate alone is not a reliability or safety requirement.

## Working process

Use a short cycle: select a use case → describe success and failure → record the important decision → implement the smallest complete path → demonstrate it → update the evidence and next priorities.

For each capability, examine existing ROS 2 and other relevant platform implementations before committing to a rewrite. Keep experiments runnable beside the working baseline using simulation, isolated resources, or recorded inputs. Promote a replacement through contract checks and a controlled switch; uninterrupted active motion is not an assumed upgrade capability.

Keep one active hardware milestone. Software lanes run in parallel against shared contracts and virtual targets, as HEW-ADR-0002 sets out. Maintain a small backlog of assumptions to test. Review technical risks at each milestone; revise the plan when measurements contradict it. Timebox research spikes by question and exit artifact rather than accumulating more comparative surveys.

Tests should protect behavior and boundaries: action ownership, cancellation races, reconnect, schema compatibility, unavailable services, and privacy. Avoid tests that only repeat implementation details. Virtual tests run routinely; hardware tests are a separate, explicitly prepared step with the robot's conditions recorded.

Before calling a milestone complete, require a reproducible demo, its relevant failure scenarios, current documentation, and a short list of remaining limitations. Maintain benchmarks as observations tied to hardware, OS, dependency versions, workload, and date.

## Documentation ownership

- `research/`: dated evidence and alternatives, with corrections linked explicitly.
- `docs/planning/`: project intent, proposals, use cases, risks, and the decision queue.
- `docs/decisions/`: accepted or superseded ADRs, beginning with the confirmed ROS 2 integration direction.
- Future `docs/specs/`: implementable contracts and acceptance criteria for the next slice.
- Future `docs/runbooks/`: installation, operation, recovery, and hardware-specific procedures proven during implementation.

Create those future directories when there is content to put in them. The memory project's wiki remains a referenced input; new Hewnity work belongs here. Use ordinary relative links, stable IDs, a date, and status. Do not duplicate entire source documents or inherit a tooling requirement without a benefit.

Decision status and validation status are separate: **proposed / accepted / superseded** says whether a choice governs implementation; **unverified / tested under stated conditions** says what evidence supports it. The owner sets goals and scope; routine implementation choices can proceed within an accepted slice without repeated approvals.
