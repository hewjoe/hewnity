# Architecture and decision register

Date: 2026-11-08. Updated: 2026-11-09 and 2026-11-28. Status: the ROS 2 integration direction is accepted in [HEW-ADR-0001](../decisions/0001-ros2-first-integration.md). HEW-ADR-0002 to 0008, accepted on 2026-11-28, settle the decisions marked in the queue below. The rest of this document is proposed.

## Direction and architectural hypothesis

Hewnity provides a common way to configure, observe, authorize, and supervise capabilities while leaning heavily on ROS 2 from the beginning. ROS 2 compatibility and first-class integration are project requirements. Its role includes the capabilities needed for the first InMoov slice, rather than being deferred to navigation on a later robot.

MyRobotLab is another candidate capability provider, and custom code can supplement or replace individual capabilities for functionality, performance, or experimentation. The integration could use a plugin ecosystem, a small programmatic mapping interface, a ROS-native application layer, or a combination. These mechanisms remain open for research and debate.

Keep the first implementation small and reuse underlying execution mechanisms. A Hewnity module is not automatically another service or process; choose process boundaries according to the integration, deployment, timing, and fault-isolation requirements. Physical fault containment must exist below any host process that can stall or crash.

```mermaid
flowchart TB
    UI[CLI and operator UI] --> API[Authenticated capability API]
    AI[Optional conversation and agent] --> API
    AI <--> MEM[Optional memory gateway]
    API --> SUP[Local action supervisor and resource ownership]
    SUP --> ROS[First-class ROS 2 integration]
    SUP --> MRL[Candidate MyRobotLab integration]
    SUP --> CUSTOM[Optional custom capability provider]
    SUP --> SIM[Virtual or simulation adapter]
    ROS --> EXEC[Selected execution stack and local controller]
    MRL --> EXEC
    CUSTOM --> EXEC
    EXEC --> CTRL[Actuators]
    STOP[Independent physical stop and local fault response] --> CTRL
    ROS --> OBS[Observations and operation records]
    MRL --> OBS
    CUSTOM --> OBS
    SIM --> OBS
    OBS --> API
    OBS --> LOG[Bounded diagnostic recording]
```

The providers are alternative or complementary bindings for different capabilities; the arrows do not authorize concurrent writers to the same physical resource. The independent-stop box is a hardware-specific responsibility to verify, not a claim that the existing robot already implements it. The diagram shows logical responsibilities; it does not prescribe a microservice topology or require that all providers be built initially.

## Shared concepts

| Concept | Meaning |
|---|---|
| Robot instance | A stable identity plus its installed hardware, configuration revision, and available capabilities |
| Assembly | A logical body part or module, such as head, arm, or drive base |
| Power domain | A group sharing power and its physical switching/fault boundary |
| Controller | The device or process issuing electrical outputs; it may serve several assemblies or power domains |
| Capability | An operation with typed inputs, resource requirements, authorization, preconditions, and result semantics |
| Capability provider | A ROS 2 integration, another platform integration, or custom implementation advertising the capability contracts and extensions it actually supports |
| Capability binding | The explicit selection of a provider and version for a robot's capability or resource group |
| Observation | A timestamped value with source, units/frame where relevant, and quality/freshness |
| Operation | One accepted request with ownership, progress, cancellation, outcome, and supporting evidence |
| Robot profile | The composition and capability mappings for a robot family; per-instance calibration remains separate |

Keep assembly → actuator → controller → power-domain relationships explicit. Logical grouping does not imply an independently switchable power zone or a network process. Track communication health, observed power, arming, calibration validity, and faults independently. An absent controller is not evidence that its actuators have no power.

## Capability contracts

Use specialized capabilities with a common envelope. Examples are `joint.move`, `gesture.play`, `base.drive`, `navigation.go_to`, `speech.say`, and `memory.recall`. The first milestone needs only the selected part's movement, state, cancellation, and operator setup operations.

Shared execution rules:

1. The server authenticates the principal and resolves its permission scope. A caller-supplied `actor` or recognized face is not authority.
2. Validate target robot, capability, input units, resource availability, configuration/calibration revision, and operating mode before dispatch. Reject invalid physical requests explicitly; any supported limiting behavior must report the effective command.
3. Attach a unique operation ID, request/deduplication ID, trace ID, and validity bounds. Bind work to the current controller session so a reboot or reconnect invalidates old commands.
4. Acquire ownership of affected resources. Manual control, autonomous behavior, calibration, and recovery cannot independently command the same actuator. The initial policy can reject contention rather than implement blending.
5. Distinguish `accepted`, `running`, and terminal outcomes such as `completed`, `cancelled`, `failed`, `expired`, or `outcome_unknown`. Cancellation requested is not cancellation confirmed.
6. Report the evidence supporting completion. An MCU trajectory reaching its commanded endpoint is not measured physical arrival on a servo without feedback. Expose the estimate or lack of measurement.
7. After a crash with ambiguous execution, reconcile observations and require the appropriate rearm procedure. Do not retry physical operations automatically because an acknowledgment was lost.

Discrete actions, continuous commands, telemetry, and media need different semantics. A trajectory is an owned action. A velocity stream is bounded, sequence-checked, and expires when updates stop. Telemetry can use a bounded latest-value policy, while faults and operation transitions need explicit handling and loss reporting. Large image/audio data should have a dedicated path rather than blocking command handling.

REST, CLI, and MCP may share domain handlers. They do not need to expose identical permissions or every low-level operation. MCP is an optional agent-facing adapter; it is not the control loop or the definition of the platform's domain model.

A provider must declare unsupported behavior rather than simulate a guarantee it cannot meet. Shared contracts must not hide useful native functionality: add typed, versioned extensions and controlled native access where needed. Document how ROS tools, MyRobotLab interfaces, and Hewnity callers share ownership so a native command path cannot compete with an active Hewnity operation.

## Integration mechanisms to research

Resolved on 2026-11-28 by [HEW-ADR-0003](../decisions/0003-runtime-shape-and-integration-mechanism.md): a programmatic provider interface with explicit adapters. The comparison below is kept as the record of alternatives.

| Candidate | Potential merit | Question to resolve with a small experiment |
|---|---|---|
| Programmatic facade with explicit adapters | Small initial surface; direct mappings between Hewnity capabilities and platform APIs | How much mapping code is needed for progress, cancellation, errors, and platform-specific features? |
| Plugin/provider ecosystem | Independently packaged integrations, capability discovery, and selectable implementations | When do packaging, compatibility negotiation, lifecycle, and isolation justify the extra framework? |
| ROS-native application layer with adapters for other providers | Close use of ROS interfaces and tooling throughout early development | Which Hewnity contracts should be ROS-native, and what boundary permits MyRobotLab or custom providers without excessive coupling? |

These options are not mutually exclusive. Compare them using one InMoov operation, its observations, cancellation, backend failure, and a second provider or test double. Include setup effort, latency, dependency/version coupling, troubleshooting, and access to native features. A plugin ecosystem is a credible growth path, not a prerequisite for the first operation. Do not decide the architecture merely by selecting a plugin library.

## Incremental replacement and continuity

Maintain a versioned binding between each capability/resource group and its provider. Working providers remain available while replacements are developed; experiments can use simulation, isolated hardware, or read-only replay. A custom provider can itself be a ROS 2 component or expose an explicit ROS mapping.

For promotion into ongoing use:

1. Run the common behavioral scenarios plus provider-specific tests; compare functionality, observed performance, and limitations with the existing baseline. A learning experiment need not be faster, but any operational substitution must meet the selected contract.
2. Preserve consumer-facing meaning and version the interface when behavior changes. Record provider, configuration, calibration, and dependency revisions with validation results.
3. Prepare a controlled handover: finish or cancel affected operations, confirm physical state, revoke/release the old writer, select the new binding, and rearm as required. Keep unaffected capabilities operating where their dependencies allow it.
4. Retain the previous provider and compatible configuration for rollback. Rollback follows the same ownership and state checks; never automatically replay motion or fail over to another physical writer after an ambiguous failure.

Minimal interruption is a design goal. Live controller hot-swapping, perfect equivalence, and zero downtime are not assumed. Measure the interruption and validation effort during the substitution experiment.

## State and time

Maintain distinct fields or records for desired, commanded, estimated, measured, and simulated values. Include the source, observation time, reception time, units, frame, uncertainty where meaningful, and a stale/unknown indication. A cached value does not become current because a client read it recently.

Use stable robot-scoped IDs and explicit coordinate frames. Prefer meters, radians, and seconds internally, with human-friendly display units and explicit conversions at legacy boundaries. A servo shaft angle, a tendon-driven joint angle, and a PWM pulse width are separate quantities with a calibrated mapping.

Use monotonic time for local deadlines and wall-clock timestamps for human timelines. Cross-host timestamps require a stated clock model and uncertainty; never compare unrelated monotonic clocks. The local executor enforces bounded validity, including after disconnect. Simulation/replay uses a separate clock and cannot publish commands into an armed hardware session.

Keep operational state and historical memory distinct. Current motion authority depends on fresh operational observations, never a recalled conversation or inferred personality model. Memory can consume selected events with provenance; it is not the authoritative live robot-state store.

Assign an authoritative producer to each operational observation. Hewnity may expose a projection of ROS 2 or MyRobotLab state; this does not require a competing source of truth or an independent controller for that state.

## Configuration and models

Separate robot-family description, installed topology, actuator mappings, per-instance calibration, behavior policy, and secrets. Configuration load validates without changing hardware or rewriting files. Apply physical changes only in an appropriate disarmed/setup state, record the active revision, and provide a known-good rollback.

URDF is a candidate interchange format for geometry and kinematics. Use explicit additional artifacts for actuator parameters, control configuration, and simulator dynamics. MuJoCo's documented URDF support is limited relative to MJCF; a valid URDF alone is not a validated physical twin. [MuJoCo modeling guide](https://mujoco.readthedocs.io/en/stable/modeling.html#urdf-extensions).

A lightweight virtual backend should test action and fault behavior before a physics model is available. A physics backend later adds model-dependent checks. Both must identify their limitations; neither should falsely advertise hardware feedback or stopping guarantees.

## Integration boundaries

**Memory:** use the memory gateway, with scoped callers and explicit egress policy. Hewnity owns robot/capability/operation identity; the memory system owns person identity and durable memory. Exchange versioned events with source IDs, robot/session IDs, event time, and privacy metadata. Define bounded buffering, deduplication, and deletion behavior before enabling durable delivery. Memory downtime must produce a visible degraded capability, not a motion failure.

**Home systems:** use an allow-listed adapter to the existing MQTT/Home Assistant environment when needed. Household observations and authorized actions have different permissions. Do not route unrestricted home events straight into motion commands.

**ROS 2:** first-class integration from M1, with a tested and documented subset of interfaces. Define mappings for operations and observations, including names, schemas, units, frames, timestamps, goal IDs, feedback, cancellation, timeouts, and errors. Reuse native execution, lifecycle, and tooling where appropriate. Nav2 is a later example of a reusable capability, not the limit of ROS 2's role. [Nav2 Simple Commander](https://docs.nav2.org/rolling/configuration_and_development/simple_commander_api/simple_commander_api/). Native Zenoh messages do not acquire ROS semantics just because both sides use Zenoh; ROS-specific mapping remains necessary. [rmw_zenoh design](https://github.com/ros2/rmw_zenoh/blob/rolling/docs/design.md).

**MyRobotLab:** candidate integration for existing services, behaviors, and hardware access that remain useful. Map its application interfaces through the selected capability boundary and expose limitations honestly. This differs from a direct MrlComm firmware adapter, which bypasses MyRobotLab. The Java runtime can remain inside this integration; Hewnity's own implementation does not have to adopt it.

**Custom capabilities:** support optimized code, missing functionality, and experiments through the same declared contracts. Preserve ROS interoperability where a capability participates in ROS workflows. A new implementation must not force unrelated clients, robot profiles, or validation scenarios to be rewritten.

**Extensions:** initially support trusted project code with explicit interfaces. In-process plugins are not a security sandbox. Hardware write access must be owned by the designated executor. Do not add a third-party plugin marketplace or hot reload of active hardware drivers to the first slice.

## Alternatives to evaluate

| Approach | Useful when | Cost or risk | Proposed posture |
|---|---|---|---|
| Hewnity application with first-class ROS 2 providers | Reuse robotics functionality while developing shared Hewnity workflows | Interface mapping and overlapping responsibility must be managed | Confirmed direction; adapter/plugin/application-layer mechanism remains open |
| ROS-native Hewnity application | Tight integration with ROS tooling benefits the initial capabilities | Other providers need a well-defined boundary | Evaluate as an implementation of the confirmed direction |
| MyRobotLab provider alongside ROS 2 | Existing behaviors and hardware paths remain useful | Additional runtime and imperfect capability mappings | Candidate integration, not a mandatory dependency or an automatic retirement target |
| Focused custom provider in Python, Rust, or another suitable language | Missing functionality, measured performance needs, or deliberate experimentation | Implementation and maintenance ownership | Allow incrementally; validate before replacing ongoing use; language alone proves no timing guarantee |
| Other platform providers | Their functionality removes substantial work | Fit, migration, dependency and operating constraints | Evaluate per capability through the same integration boundary |

## Decision queue

HEW-D4's ROS 2 direction is **accepted** through HEW-ADR-0001. HEW-D2, D3, D5, D6, D7, D9, and D12 were **accepted** on 2026-11-28 through HEW-ADR-0003 to 0008; none is validated yet. The other choices remain **proposed or open**. MyRobotLab is an allowed candidate integration; no implementation has been selected or validated merely by listing it here.

| ID | Decision | Working recommendation | Evidence or trigger to finalize |
|---|---|---|---|
| HEW-D1 | First part and provider | One manageable InMoov joint, then its containing part; prefer reuse through ROS 2, consider MyRobotLab integration, add a focused driver if needed | Actual board/firmware, wiring, known range, initial-pose and stop procedures; demonstrated provider support |
| HEW-D2 | Runtime shape | **Accepted 2026-11-28:** ROS-native execution below a thin Python layer ([HEW-ADR-0003](../decisions/0003-runtime-shape-and-integration-mechanism.md)) | Validate with one complete ROS-integrated operation path and fault tests on the target host |
| HEW-D3 | Network transport | **Accepted 2026-11-28:** the ROS 2 middleware for the robot graph, HTTP for surfaces, no Hewnity bus (HEW-ADR-0003) | Validate topology, authentication, payloads, disconnect behavior, latency, and operational burden |
| HEW-D4 | ROS 2 role | Accepted: compatible platform with first-class ROS 2 integration and heavy early reuse; exact supported subset remains to be specified | HEW-ADR-0001 records intent; M1 validates mappings, cancellation, failure behavior, and the selected ROS/package versions |
| HEW-D5 | Configuration/tooling | **Accepted 2026-11-28:** ROS 2 Jazzy, Python 3.12, `uv`, `pixi` with RoboStack, Docker for CI and the robot ([HEW-ADR-0004](../decisions/0004-languages-environments-and-packaging.md)) | Validate with a reproducible installation of Hewnity and the ROS integration on the target OS/architecture |
| HEW-D6 | Public interfaces/UI | **Accepted 2026-11-28:** CLI first, FastAPI, generated MCP tools, TypeScript UI ([HEW-ADR-0006](../decisions/0006-operator-and-agent-interfaces.md)) | Validate that the same domain rules are exercised from every surface; usable status and cancellation |
| HEW-D7 | Simulation | **Accepted 2026-11-28:** five targets (fake, mock, sim, hardware, replay); physics deferred until a capability needs it ([HEW-ADR-0007](../decisions/0007-virtual-targets-and-simulation.md)) | Required model fidelity, conversion effort, execution speed, and explicit test limitations |
| HEW-D8 | Memory engines | Preserve the memory gateway boundary; compare a minimal baseline with the existing Graphiti/Honcho proposal | Synthetic recall, correction, deletion, latency, and operating-cost results; no silent reversal of the memory project's ADRs |
| HEW-D9 | Diagnostics | **Accepted 2026-11-28:** record by default, in three tiers, against a metric catalog ([HEW-ADR-0008](../decisions/0008-data-recording-and-observability.md)) | A disconnect or failed move can be diagnosed from its record; sensitive payload review; recorder overhead measured on the target host |
| HEW-D10 | Network identity | Local trusted operation initially; authenticated and encrypted access before non-loopback control; reuse established identity tooling when needed | Deployment boundary and role tests; OIDC only when a real user/account need exists |
| HEW-D11 | License and distribution | Decide before publishing packages/assets; maintain provenance separately for code, models, and meshes | Intended audience and exact dependencies/assets; never assume a plugin boundary settles terms |
| HEW-D12 | Integration mechanism | **Accepted 2026-11-28:** a programmatic provider interface with explicit adapters (HEW-ADR-0003) | Validate with one mapped operation and a second provider; preserve native features and measure implementation burden |
| HEW-D13 | Capability replacement | Versioned bindings, shared validation scenarios, controlled handover, and rollback to the working provider | Substitution rehearsal including failure during activation, single-writer enforcement, and recorded interruption |

NATS remains a transport alternative if durable distributed work becomes a concrete need. A bus selection must not be used to outsource command expiry or replay policy. Foxglove's Python SDK already supports live visualization and MCAP, so a custom rosbridge implementation is not required for that use case. [Foxglove Python SDK](https://docs.foxglove.dev/docs/getting-started/python).

## Questions that matter next

1. Which InMoov part/joint can be tested with the least mechanical risk, and which controller/firmware actually drives it?
2. What power switching, independent stop, mechanical support, feedback, and known calibration exist for that part?
3. Which host and OS will run it, and how will it connect to the controller?
4. What weekly time and hardware budget should constrain the first milestone? Avoid scheduling commitments until this is known.
5. Is initial operation local to the host, or is LAN control part of the first usable result?
6. Is the longer-term distribution goal personal use, an open-source builder platform, or a possible product?

Questions 1–3 gate hardware-specific implementation and powered testing. They do not block refining the platform contracts or building a virtual demonstration. Voice providers, frontend framework, a Rust migration, and full gesture parity are later decisions.
