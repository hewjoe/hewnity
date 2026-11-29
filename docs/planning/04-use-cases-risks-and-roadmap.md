# Use cases, risks, and roadmap

Date: 2026-11-08. Updated: 2026-11-09 for the [accepted ROS 2 integration direction](../decisions/0001-ros2-first-integration.md). Status: proposed milestones and validation plan; no hardware or performance results are claimed.

**Direction update, 2026-11-28:** [HEW-ADR-0002](../decisions/0002-development-model-and-priorities.md) changes how the milestones run. M0 to M2 remain the serial hardware path, with every gate below. Software lanes run in parallel against shared contracts and virtual targets. The agent surface and the data plane, described under M4, start in the first software wave on virtual targets only, and M3's simulated mobile experiment may run alongside M1. An agent's authority over hardware still waits for the M4 conditions.

The first outcome, selected by the owner, is reliable control of one InMoov part. Later robots include Spot Micro, small indoor rovers, and RC cars on private land. Dates and effort estimates remain open until available time, hardware, and the first part are established.

ROS 2 is part of the first software milestone. Reuse existing platform capabilities to reach the outcome, with MyRobotLab as another candidate integration and custom code available for improvements or experiments. Keep the current working provider available while validating replacements; integration architecture is researched through the same small slice.

## Use cases

| ID | Scenario | Success and failure behavior | First relevant milestone |
|---|---|---|---|
| HEW-UC1 | Start the selected InMoov part | Show correct robot/controller/config, disarmed state, calibration validity, and unknown or measured pose; startup emits no motion | M1/M2 |
| HEW-UC2 | Operator requests a bounded movement | Validate the envelope, return an operation ID, show progress/result evidence, and support cancellation; reject expired, invalid, or conflicting work | M1/M2 |
| HEW-UC3 | Cable, host, or controller fails during movement | Local fault response behaves as documented; status becomes unavailable/unknown; reconnect does not resume the old command | M1/M2 |
| HEW-UC4 | Set up or revise calibration | Dedicated setup mode holds exclusive control, preserves provenance, uses an appropriate initial-pose procedure, and records a reviewable change; no automatic hard-stop search | M2 |
| HEW-UC5 | Operate a partial robot | Report which assemblies and power domains are available; refuse gestures requiring an unavailable resource; do not confuse lost communication with power-off | M3 |
| HEW-UC6 | Diagnose a failed move | Trace request, authorization, active configuration, command dispatch, observations, fault, and recovery using one operation ID | M1 onward |
| HEW-UC7 | Work while hardware is disconnected | Run the same public action contract against a virtual backend, including fault injection; clearly identify simulated state | M1 |
| HEW-UC8 | A rover accepts a destination | Map a navigation backend's progress/cancel/failure into the shared operation model without making navigation depend on a humanoid joint model | M3, simulation first |
| HEW-UC9 | Operate a Spot Micro or RC car | Use robot-specific execution, command expiry, and stop behavior; validate on a supported fixture or bounded test area before freer movement | Later, separate hardware gates |
| HEW-UC10 | Ask what the robot can do now | Answer from fresh capability/state observations with their uncertainty; an agent cannot grant itself control or edit operating limits | M4 |
| HEW-UC11 | Recall a consenting person's earlier conversation | Return relevant information and provenance only to authorized recipients; handle unknown listeners, unavailable memory, and cloud restrictions explicitly | M4, synthetic first |
| HEW-UC12 | Correct or forget information | Correct dependent representations or run an auditable deletion/suppression job; retries and restored data do not silently recreate the forgotten information | M4 |
| HEW-UC13 | Invoke a ROS 2 capability through Hewnity | A real ROS 2 target receives the mapped operation; observations, progress, cancellation, and errors retain their documented meaning; record tested versions | M1 |
| HEW-UC14 | Reuse a useful MyRobotLab capability | Existing functionality is accessible through the selected integration boundary, with explicit limitations and exclusive control of shared hardware | M2/M3 if selected |
| HEW-UC15 | Replace one capability's provider | Candidate passes the shared scenarios, controlled handover prevents competing writers, rollback restores the working binding, and unrelated clients retain their contracts | M1 virtual rehearsal; M3 concrete provider comparison |
| HEW-UC16 | Experiment with custom functionality | Run custom code in an isolated or virtual setup beside the working baseline, preserve ROS interoperability where relevant, and compare behavior before promotion | M1 onward as scoped experiments |

## M0: make the first slice implementable

Deliver a short specification for one joint and its containing InMoov part. Record hardware inventory, controller/firmware, wiring and power mapping, host/OS, known mechanical range, feedback limitations, initial-pose procedure, and the hardware-specific stop/recovery procedure.

Select a supported ROS 2 environment and identify reusable components for this slice. Specify the initial capability mapping, which system owns execution and state, and the boundary for another provider. Compare a programmatic facade, plugin/provider approach, and ROS-native application layer using this operation. Evaluate MyRobotLab reuse against the actual hardware path; a new firmware client is not assumed necessary.

Define accepted/running/terminal semantics, cancellation, ownership, stale state, command validity, and config revision handling. Fill in relevant timing bounds with their rationale. Record whether the current firmware can satisfy them and what independent protection is required.

**Exit:** someone can implement the initial ROS 2 integration against a virtual target and prepare the bench setup without inventing execution or physical behavior. The supported interface subset and open integration choices are explicit. Missing protection remains an explicit blocked hardware gate.

## M1: demonstrate the complete software path

Implement a thin Hewnity application with validated configuration, a small CLI, supervision mapped to the selected execution layer, and structured diagnostics. Exercise a real ROS 2 integration against a virtual or simulated target. Keep a small test double for isolated fault and provider-substitution tests. Defer an additional Hewnity message bus, a general plugin framework, and a physics model until needed; ROS 2 itself is part of this milestone. The operator UI and the agent surface are built in parallel lanes on virtual targets (HEW-ADR-0002) and are not part of this milestone's exit.

Acceptance scenarios:

- Startup and config reload never initiate movement.
- A valid command reaches the documented result with an operation ID and explicit evidence type.
- Out-of-range, non-finite, wrong-unit, expired, unauthorized, or wrong-robot requests are rejected before backend output.
- A duplicate request does not execute twice; competing callers cannot acquire the same resource simultaneously.
- Cancel-before-dispatch, cancel-during-execution, and cancel/completion races have defined results.
- Disconnect, process restart, and controller-session changes invalidate pending work and require the documented rearm path.
- Stale observations are visible; a virtual measurement cannot be mistaken for a hardware measurement.
- Delayed consumers and bounded queues do not silently discard fault/operation transitions or indefinitely delay cancellation.
- The ROS 2 mapping preserves the specified operation identity, state, progress, cancellation, and errors; unsupported semantics are explicit.
- Switching a virtual capability binding and rolling it back preserves the calling workflow and validation scenarios; failure during activation leaves no competing writer.
- Record the actual ROS distribution/package versions and setup effort. Mock-only success is not reported as ROS compatibility.

**Exit:** a reproducible demo through actual ROS 2 interfaces and passing behavioral tests for HEW-UC1/2/3/6/7/13, plus the virtual handover cases in HEW-UC15. These tests establish the tested software integration only. Record the integration-mechanism findings before expanding the framework.

## M2: make one real InMoov part reliable

Connect the selected reusable hardware path through the capability boundary, preferring existing ROS 2 functionality where it fits. A MyRobotLab integration can preserve working services and behaviors; a focused custom adapter is an option when needed. If a direct MrlComm client is selected, verify the exact board/protocol against the relevant source/schema at this point. That is a justified targeted legacy-source read; do not assume the separate old `mrlcomm` checkout matches running firmware.

Begin with a mechanically supported or unloaded setup appropriate to the mechanism. Verify the independent stop and local response to host loss before connected-limb movement. If the legacy controller cannot provide the required containment, revise the controller/protection plan before proceeding. The initial unknown physical pose needs a specific procedure; slow commands alone do not resolve it.

Demonstrate bounded movement, cancellation, normal shutdown, cable loss, host failure, controller restart, and manual recovery. Record the actual operating envelope and timing on the target hardware. Automatic hold, brake, torque-off, or other responses must follow the part-specific analysis. Do not test faults by intentionally overloading the robot.

**Exit:** HEW-UC1/2/3/4/6 pass on the selected part, within the recorded conditions; include HEW-UC14 if MyRobotLab is used. The runbook identifies the active provider, recovery/rollback path, and limitations, especially any absence of position feedback. This is the first useful release and the baseline retained for later experiments.

## M3: test reuse before expanding the platform

Extend to the containing part or a second assembly as needed to prove shared-controller and partial-robot behavior. Add only the operator UI needed to display availability, calibration, ownership, and recovery.

Extend the established ROS 2 integration with a timeboxed simulated mobile experiment, evaluating Nav2 for navigation. Demonstrate status, goal submission, cancellation, stale localization, backend loss, and operation-result mapping. Record setup effort and changes required to shared contracts.

For one already working capability, compare an alternative provider: a MyRobotLab integration, another ROS 2 implementation, or a scoped custom experiment. Use simulation or isolated resources while the baseline remains usable. Exercise the shared scenarios, controlled handover, failed activation, and rollback. Measure interruption and any semantic differences; do not command the same physical resource from both providers.

**Exit:** the common API fits two capability families, and one provider replacement has a demonstrated validation and rollback path. Use the evidence to refine the integration mechanism and supported compatibility matrix. ROS 2's first-class role is already confirmed; this milestone evaluates the implementation and extensibility, not whether ROS 2 should be included.

## M4 and beyond: add intelligence and richer behavior

Add a small curated set of gestures and state queries before full legacy parity. Add richer kinematics/physics where those gestures or locomotion require it, with model validation against the real configuration.

Exercise the memory boundary with synthetic people and conversations first. Compare a minimal memory baseline to the proposed engines, including recall, correction, provenance, all-recipient disclosure, deletion, latency, and service count. Resolve the privacy findings in [the review](01-review.md) before household ingestion. Conversation consumes current capabilities and memory through explicit interfaces; neither a model response nor a remembered fact grants motion authority.

Then expand to Spot Micro and mobile hardware through separate operating envelopes and fault tests. A quadruped's support/balance behavior and an RC car's steering/braking cannot inherit the InMoov's stop response by default.

## Risk register

Priority indicates when evidence is needed, not a numerical probability estimate. The maintainer is the initial owner; assign component owners when implementation starts. Every risk is currently open.

| ID | Risk and consequence | Mitigation and evidence to close or reduce it | Gate / residual limitation |
|---|---|---|---|
| HEW-RK1 | Unknown pose or incorrect mapping damages a mechanism on enable | Verify mapping, initial-pose procedure, conservative ranges, and physical setup; preserve measured versus estimated state | Before powered tests; open-loop position remains uncertain |
| HEW-RK2 | Host loss leaves actuator output active | Verify controller-local fault response and an independent stop; exercise controlled disconnects with appropriate support | M2; a host-only watchdog cannot cover its own crash |
| HEW-RK3 | Universal torque-off or retreat causes a fall or worsens a jam | Analyze the selected mechanism and validate its response; separate routine cancel, fault stop, and emergency stop | Every new hardware profile |
| HEW-RK4 | Stale, duplicate, or competing commands cause unexpected movement | Single resource ownership, session invalidation, bounded validity, deduplication, and cancel/restart fault tests | M1/M2; ambiguous physical outcomes remain explicitly unknown |
| HEW-RK5 | Simulation creates false confidence | Version the actual model/calibration, test conversion, document sensing gaps, and retain local constraints and hardware tests | Before using sim to authorize a capability; external obstacles can change |
| HEW-RK6 | Building a general platform delays a usable robot | One active hardware slice; a golden-path demo that every software lane keeps passing; a cap on concurrent lanes set by the owner's review capacity (HEW-ADR-0002) | Every milestone review |
| HEW-RK7 | InMoov-specific abstractions create a rewrite for rovers/Spot Micro | Distinguish capability families and physical topology; run the simulated mobile experiment | M3 before stabilizing a public SDK |
| HEW-RK8 | Privacy rules leak to bystanders or providers | Explicit consent/recipient/channel policy; restrict unknown listeners; egress checks before every provider call; adversarial synthetic cases | Before household recording or cloud use |
| HEW-RK9 | Multi-store memory diverges or resurrects deleted data | Per-destination idempotency/status, retry suppression, derived-data invalidation, restore procedure, and deletion tests | Before durable personal memory; backup retention limits must be explicit |
| HEW-RK10 | Unverified upstream or compatibility claims cause wasted work | Pin only after a target-host spike; record source version, actual environment, and maintenance cost | At dependency adoption and upgrades |
| HEW-RK11 | Config, firmware, or schema changes silently alter behavior | Versioned contracts, migration/rollback fixtures, startup compatibility checks, active-revision recording | Before upgrading physical deployments |
| HEW-RK12 | Diagnostics expose personal data or fill storage | Bounded rotation, payload minimization, protected access, deletion policy, and disk-pressure behavior | Before recording; audit data also needs retention rules |
| HEW-RK13 | Credentials or extensions bypass supervision | Authenticated boundary, scoped permissions, sole actuator writer, protected credentials; treat in-process plugins as trusted code | Before LAN access or third-party execution |
| HEW-RK14 | Code/model/mesh terms conflict with distribution goals | Asset/dependency provenance inventory and review of exact terms before packaging | Before public distribution; unresolved assets stay out of a release |
| HEW-RK15 | A generic abstraction hides useful native features or changes operation semantics | Document the supported common contract, typed provider extensions, and mappings; compare actual ROS integration and provider-specific cases | M1 and every new provider; declare unsupported behavior |
| HEW-RK16 | Provider replacement interrupts validation or creates competing physical writers | Retain the baseline and config; rehearse controlled handover, failed activation, and rollback; record interruption | Virtual in M1, concrete comparison in M3; no assumed active-motion hot swap |
| HEW-RK17 | Multiple platforms duplicate state/control ownership or create version coupling | Explicit authoritative state and execution owners, tested dependency matrix, and traceable bindings; reuse existing lifecycle mechanisms | M0/M1 and integration upgrades |

## Validation ladder

Progress through contract tests, virtual fault injection, protocol/emulator checks, controlled bench tests, attached-part tests, and finally scenario tests on the whole robot. Carry the same action/state semantics through each stage, while stating what each stage cannot establish.

Software tests should run without hardware. Hardware results must record configuration, firmware, host, mechanical setup, feedback available, observed timings, and the date. Verify worst observed failures as well as normal latency; a percentile alone is insufficient to choose a physical stop bound.

Run common contract scenarios against each provider's supported subset, with additional tests for native behavior. Keep provider and package versions in every report. Compare candidates against the retained working baseline using the same scenarios; preserve its reproducibility while experimenting.

Add recording/replay for diagnosis when useful, but keep replay isolated from physical outputs. Apply privacy rules to logs, traces, recordings, evaluation fixtures, and derived data, not only to the conversational database.

## Traceability for the first release

| Goals | Use cases | Main risks | Evidence |
|---|---|---|---|
| HEW-G1, HEW-G2 | HEW-UC1/2/3 | HEW-RK1/2/3/4 | Virtual fault suite, hardware stop/disconnect demonstration, recovery runbook |
| HEW-G3 | HEW-UC2/6 | HEW-RK6/10 | Run the selected manual path with internet and optional services unavailable |
| HEW-G4, HEW-G5 | HEW-UC4/6 | HEW-RK11/12 | Invalid-config rejection, known-good rollback, trace of a failed movement |
| HEW-G6 | HEW-UC5/7/8 | HEW-RK7 | Partial-robot cases and simulated mobile adapter report in M3 |
| HEW-G7 | HEW-UC6 | HEW-RK6/10 | Target-host resource/latency baseline and documented diagnosis effort |
| HEW-G8 | HEW-UC11/12 | HEW-RK8/9 | Synthetic privacy, egress, correction, and forget tests before M4 ingestion |
| HEW-G9 | HEW-UC13 | HEW-RK15/17 | Actual ROS 2 integration results and supported-version record in M1 |
| HEW-G10 | HEW-UC14/15/16 | HEW-RK4/16/17 | Shared provider scenarios, virtual handover/rollback in M1, concrete substitution report in M3 |

For each implemented slice, attach the evidence to its specification or decision record and update this table's status. Deferred goals remain visible; they are not implied by completing the first hardware demonstration.
