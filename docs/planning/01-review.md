# Review of the existing work

Date: 2026-11-08. Updated: 2026-11-09 to reflect the owner's [accepted ROS 2 integration direction](../decisions/0001-ros2-first-integration.md). Status: review and recommendations; detailed implementation remains proposed.

## Assessment

The existing work is a useful technology survey and a strong record of lessons from MyRobotLab. It is not yet a unified project foundation. The biggest improvement is to connect user outcomes to explicit system responsibilities, failure behavior, and evidence before committing to a large stack.

The owner's confirmed priority is **reliable control of one InMoov part**. Future vehicles are small indoor rovers and RC cars on private land. The owner has also confirmed that early Hewnity work should lean heavily on ROS 2, with compatibility and first-class integration established from the beginning.

Recommendation: build Hewnity's common workflows and supervision around ROS 2 and other useful capability providers. MyRobotLab can be another integration, and custom implementations can provide improvements or support experimentation. Keep the choice of plugin ecosystem, programmatic adapter, or ROS-native application layer open for investigation. A single platform does not require every robot to use the same controller, simulator, middleware, or motion planner.

## What is worth preserving

- The control/controller separation, partial-robot support, typed configuration, and firmware lessons in [research 01–03](../../research/README.md).
- Platform and hardware adapters as migration boundaries. Existing MyRobotLab functionality and hardware can remain useful while Hewnity develops; a direct MrlComm driver is one possible path, not a prerequisite.
- Simulation and virtual backends as ways to run software without a connected robot.
- A curated agent interface, with enforcement outside the language model.
- The memory project's provenance, identity ownership, component contracts, ADRs, and evaluation scenarios. Its [vision](../../../inmoov-memory/knowledge/wiki/overview/vision.md) also identifies learning and intuitive interaction as goals worth retaining.

## Findings that should change the plan

### F1. The architecture comparison favors unbuilt custom features

In [research 07, sections 2–3](../../research/07-requirements-options-and-recommended-direction.md), the custom platform receives filled circles for auth, configuration, observability, tools, and multi-robot support. These are mostly proposed implementation work. ROS 2 is scored against what exists today. The conclusion that custom development wins is therefore stronger than the comparison supports.

Under the confirmed ROS 2 direction, compare reuse, integration, and custom implementation per capability. Score what is reusable, what must be built, integration effort, maintenance ownership, and measured target-host behavior separately. Do not count an available library as an implemented platform feature. Experiments may also be justified by learning value, with promotion into ongoing use subject to the shared validation criteria.

### F2. Mobile robots change the ROS 2 tradeoff

The survey primarily evaluates a stationary humanoid and hobby servos. Rovers and RC cars add localization, maps, odometry, navigation, command timeouts, and vehicle-specific steering constraints. These should influence the boundaries now even though implementation comes later.

Nav2 exposes navigation, feedback, cancellation, and lifecycle operations through a Python API. This is a useful candidate for a later mobile capability within the ROS 2 integration; ROS 2 participation starts in the first slice and is not limited to navigation. An arbitrary RC car still requires integration and tuning. [Nav2 Simple Commander](https://docs.nav2.org/rolling/configuration_and_development/simple_commander_api/simple_commander_api/).

### F3. The proposed safety guarantees exceed the available evidence

[Research 07, R6 and sections 4–5](../../research/07-requirements-options-and-recommended-direction.md) asks for calibration that cannot damage parts and treats simulation preflight as the safety rail for agent motion. [Research 06, section 4.3](../../research/06-landscape-ai-voice-perception-kinematics-calibration.md) suggests approaching anomalies and backing off.

These should become bounded, testable requirements. An open-loop PWM command is not a measurement of joint position. A rail-current anomaly does not identify which tendon is loaded or establish a safe force. A simulated trajectory cannot establish the real starting pose or account for unmodeled people, friction, backlash, and wiring faults. Even small head motions need a validated operating envelope.

Use explicit arming, measured or explicitly unknown state, conservative verified ranges, and an independent stop path appropriate to the hardware. Do not automatically drive into a hard stop to discover a limit. Do not make torque-off or an automatic retreat the universal fault response: a gravity-loaded limb can fall, and a retreat can worsen a jam. Define and demonstrate the response for the selected mechanism.

The distilled [MrlComm report, key takeaway 5](../../research/02-current-state-mrlcomm-firmware-protocol.md) reports a broken MCU heartbeat. A Python bridge does not repair that. Bridge-first remains an option, but the physical fault-containment gate must precede powered attached-limb testing. This review did not independently inspect or exercise the firmware.

### F4. There are two first-phase plans and no shared integration contract

[Hewnity research 07](../../research/07-requirements-options-and-recommended-direction.md) starts with actuation. The [memory roadmap](../../../inmoov-memory/knowledge/wiki/overview/roadmap.md) starts with Graphiti, Honcho, and supporting infrastructure, and later integrates with MyRobotLab. The memory folder currently contains specifications and a package skeleton; its Compose README describes files still to be written.

Use the owner's chosen InMoov milestone to sequence Hewnity. Preserve the memory design as an optional subsystem. Its unavailable state must not prevent robot startup, cancellation, or stopping. Agree on robot/session identifiers, current-state freshness, event ownership, privacy, and gateway errors before integrating. There is no need to migrate all its documents or adopt all its stores immediately.

### F5. The memory policy contains implementation-blocking contradictions

These are specification findings, not claims of an observed data leak:

| Source | Finding | Required clarification |
|---|---|---|
| [Privacy model](../../../inmoov-memory/knowledge/wiki/concepts/privacy-model.md), audience filtering; [context assembler](../../../inmoov-memory/knowledge/wiki/components/context-assembler.md), tests | For a caller whose ceiling permits the item, requiring its subject to be present can admit Alice's private information when Alice and Bob are both present. The assembler test expects exclusion when Bob is present. The robot's current household ceiling blocks private items altogether, which also limits personalization. | Authorize the requester and every recipient of the chosen output channel. Presence is context, not permission. Unknown listeners require a restrictive spoken-response policy. |
| Privacy model; [ingest pipeline](../../../inmoov-memory/knowledge/wiki/components/ingest-pipeline.md) | `unknown` consent has no clear prohibition, and an acceptance test creates a provisional Honcho peer for an unknown speaker. | Define consent separately for transient observation, durable recording, person modeling, and cloud processing before using household data. |
| Privacy model; [LiteLLM aliases](../../../inmoov-memory/knowledge/wiki/services/litellm.md) | The privacy page permits cloud routing for `converse` and `judge`; the `reason` alias is also configurable to leave the network while serving person modeling and classification. | Enforce a single egress policy before provider dispatch, including retries and fallback models. |
| [Privacy and retention](../../../inmoov-memory/knowledge/wiki/components/privacy-retention.md); ingest pipeline | Forget completion focuses on live stores; retained payloads, dead letters, archives, restored backups, and derived representations can reintroduce information. | Define deletion propagation, suppression during retries, and a backup-restore policy; include copies of personal data in recordings and diagnostics. |
| Privacy model; context assembler | Returning filtered counts so the robot can mention withheld information may reveal its existence. | Keep detailed filtering explanations in authorized administrative views; do not automatically speak them. |

### F6. A tool registry does not define execution semantics

The tool-first idea in [research 07, section 4](../../research/07-requirements-options-and-recommended-direction.md) is useful for discoverability. Motion also needs operation identity, ownership, deadlines, progress, cancellation, result evidence, and restart behavior. A CLI, browser, gesture player, and agent can otherwise issue competing commands through individually valid tools.

Define capabilities first, then expose appropriate subsets over REST, CLI, or MCP. A successful HTTP request means accepted work, not completed physical motion. High-rate sensor streams and control loops should not become tool calls.

### F7. Physical zones, controllers, and network nodes are different concepts

[Research 03](../../research/03-current-state-inmoov2.md) already notes that the default controller mapping crosses the four power zones. The later one-node-per-zone proposal hides this fact. Model assemblies, power domains, and controllers separately, with explicit mappings and fault dependencies. A missing heartbeat means communication is lost; it does not prove the servo rail is off.

### F8. Some interoperability and simulation claims are too broad

- A custom rosbridge endpoint creates protocol and graph-semantic maintenance work. Foxglove has direct Python live-data and MCAP support, so that endpoint is not necessary merely to obtain visualization. [Foxglove Python SDK](https://docs.foxglove.dev/docs/getting-started/python).
- A common Zenoh transport is not automatic ROS 2 compatibility. The current `rmw_zenoh` design uses ROS-specific serialization, names, type hashes, and discovery metadata. [Design documentation](https://github.com/ros2/rmw_zenoh/blob/rolling/docs/design.md). Research 04 acknowledges interoperability constraints, while research 05's hybrid sketch makes the alternatives look interchangeable. Specify and test the adapter explicitly.
- URDF is a useful interchange model, but it does not describe all the dynamics needed by a simulator. MuJoCo documents a subset mapping and recommends adding MJCF information when needed. Track geometry, calibration, actuator behavior, and simulator additions as related versioned artifacts. [MuJoCo modeling guide](https://mujoco.readthedocs.io/en/stable/modeling.html#urdf-extensions).

### F9. The initial scope is too large to establish reliability quickly

The current first phases combine a new bus, a firmware adapter, physics simulation, 3D UI, calibration, multiple public APIs, identity, telemetry, and later full gesture parity. The memory plan independently adds several services and stores before its final evaluation step.

Build one complete path: command → authorization and bounds → backend → status and cancellation → recorded outcome. Include failure tests in that path. Start memory evaluation with synthetic fixtures before adding household ingestion. Require evidence of benefit before running both memory engines; their existing decisions remain local to the memory project.

## Documentation and evidence quality

Use the research as a dated source archive. Its release numbers, wheel availability, latency figures, prices, project-health judgments, and license summaries are not automatically current. This review spot-checked architecture-relevant primary sources linked above; it did not repeat the entire ecosystem audit or run performance benchmarks.

The research README still described this folder as untracked in MyRobotLab; it has been updated to identify the archive's location and the new planning entry point. Several memory pages distinguish `accepted` from `verified: false`, which is useful. Preserve that distinction: a decision can be accepted while its performance or interoperability remains unproven. Avoid calling specified components built.

Use namespaced identifiers such as `HEW-G1`, `HEW-UC1`, and `MEM-R1` when referring to the memory project's `R1`; its numbering collides with the platform research. Keep a short decision record with context, alternatives, evidence, consequences, and a revisit trigger. A new documentation framework is optional; readable Markdown and working links are sufficient now.

Before distributing code, models, or meshes, review their exact provenance and terms. A process boundary or an optional plugin should not be recorded as proof that licensing questions are resolved.

## Recommended direction

Proceed with a small Hewnity application using ROS 2 from the first software milestone, explicit capability/action/state mappings, and a virtual or simulated target. Reuse the chosen platform's execution mechanisms. Evaluate a MyRobotLab integration where it preserves useful existing behavior, and introduce custom code when it offers a benefit or serves an experiment. A new internal bus or general plugin framework is not required to establish these boundaries.

Test provider substitution and rollback with the same validation scenarios, and later add a simulated rover to check that the interfaces generalize. Keep the working provider usable during experiments; switch physical control only at a documented handover point. The accompanying [charter](02-charter-and-principles.md), [architecture](03-architecture-and-decisions.md), and [roadmap](04-use-cases-risks-and-roadmap.md) make that direction concrete.
