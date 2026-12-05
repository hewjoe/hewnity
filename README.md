# Hewnity

Hewnity is a planned robotics platform for an InMoov humanoid, a Spot Micro robot dog, small indoor rovers, and RC cars on private land.

**Think big, start small, scale fast.** The first useful outcome is reliable control of one InMoov part. The longer-term aim is to reuse configuration, supervision, interfaces, observability, and intelligence across different robots.

**ROS 2 is a first-class foundation for Hewnity.** Early work leans heavily on ROS 2 and its ecosystem, with Hewnity providing shared workflows and capability interfaces. MyRobotLab is another candidate integration. Custom capabilities can add functionality, improve performance, or support experimentation while preserving compatibility with ongoing use and validation.

**Interfaces first, built in parallel.** Hewnity builds the value-add surfaces (operator tools, agent tools, configuration, data) on existing frameworks, and replaces a lower layer only for a recorded reason. Software lanes run in parallel against shared contracts and virtual targets; powered hardware stays a single, gated path.

## Start here

| Document | Purpose |
|---|---|
| [AGENTS.md](AGENTS.md) | Operating rules for coding agents and contributors; `CLAUDE.md` imports it |
| [Charter and principles](docs/planning/02-charter-and-principles.md) | Purpose, scope, values, design goals, and working process |
| [Architecture and decision register](docs/planning/03-architecture-and-decisions.md) | Boundaries, important contracts, and the decisions still open |
| [Use cases, risks, and roadmap](docs/planning/04-use-cases-risks-and-roadmap.md) | Observable outcomes, failure cases, mitigations, and milestone gates |
| [Interface sketches](docs/planning/05-interface-sketches.md) | The working baseline for the profile manifest, command line, agent tools, and recorded episodes |
| [Review of the existing work](docs/planning/01-review.md) | Strengths, gaps, corrections, and alternatives found on 2026-11-08 |
| [Research archive](research/README.md) | The earlier MyRobotLab replacement research and its sources |

## Decisions

The owner has accepted HEW-ADR-0001 to 0008. HEW-ADR-0009 is proposed. None is validated on hardware.

| ADR | Decision | Accepted |
|---|---|---|
| [HEW-ADR-0001](docs/decisions/0001-ros2-first-integration.md) | ROS 2 first; other platforms and custom capabilities integrate incrementally | 2026-11-09 |
| [HEW-ADR-0002](docs/decisions/0002-development-model-and-priorities.md) | Development model: interfaces first, AI-native, parallel lanes, record by default, language policy | 2026-11-28 |
| [HEW-ADR-0003](docs/decisions/0003-runtime-shape-and-integration-mechanism.md) | Runtime shape, integration mechanism, and transport | 2026-11-28 |
| [HEW-ADR-0004](docs/decisions/0004-languages-environments-and-packaging.md) | ROS 2 distribution, environments, packaging, checks, and security scanning | 2026-11-28 |
| [HEW-ADR-0005](docs/decisions/0005-repository-layout-and-lanes.md) | Repository layout and lane ownership | 2026-11-28 |
| [HEW-ADR-0006](docs/decisions/0006-operator-and-agent-interfaces.md) | Command line, HTTP API, agent tools, and operator UI | 2026-11-28 |
| [HEW-ADR-0007](docs/decisions/0007-virtual-targets-and-simulation.md) | The five targets, and when physics simulation is added | 2026-11-28 |
| [HEW-ADR-0008](docs/decisions/0008-data-recording-and-observability.md) | Recording, the metric catalog, telemetry tiers, and training export | 2026-11-28 |
| [HEW-ADR-0009](docs/decisions/0009-composition-root-and-seams.md) | Which package wires the lanes into one program, and the contracts at each seam | Proposed |

## Code

| Package | What it is |
|---|---|
| [packages/contracts](packages/contracts/README.md) | The shared schemas: capabilities, operations, observations, the provider interface, the profile manifest, and the metric catalog |
| [packages/testkit](packages/testkit/README.md) | A fake provider that needs no ROS, and the conformance scenarios every provider must pass |
| [packages/core](packages/core/README.md) | The supervisor: who may arm, move, and cancel, and the record of every operation |
| [packages/provider-ros2](packages/provider-ros2/README.md) | The ROS 2 provider: `joint.move` on ros2_control, tested against mock hardware |
| [packages/data](packages/data/README.md) | The recorder: operations and observations to MCAP, read back as episodes and frames |

Run `just setup`, then `just check`. Both need `uv` and `just`. The ROS 2 provider has its own environment and checks: `just ros-setup`, then `just ros-check`, which need `pixi`.

## Status and authority

As of **2026-12-05**, this repository contains research, planning, decisions, and five packages. The supervisor and the recorder are libraries tested against the fake provider. The ROS 2 provider moves joints on ros2_control mock hardware and passes the shared conformance scenarios on macOS. Nothing yet wires these into one program, there is no command line, and nothing has run on Linux or on hardware. The repository is public on GitHub with no licence chosen yet (HEW-D11), so nobody else may reuse it. CI checks the pure-Python packages and scans for secrets, vulnerable dependencies, and unsafe code; it does not run the ROS tests.

New project documentation and implementation belong in this repository. The sibling [inmoov-memory design](../inmoov-memory/README.md) supplies useful memory, privacy, and evaluation work. Links to that folder require the shared workspace; its existing decisions have not automatically become Hewnity decisions.

Use the distilled material in `research/` before reading `myrobotlab/`, `mrlcomm/`, or `InMoov2/`. Revisit original source only for a specific unresolved question, such as implementing the exact firmware protocol on an inventoried board.

Next steps: decide HEW-ADR-0009; then the next contract version, which closes the gaps the first three lanes reported; then the package that wires the lanes together, with the first whole-system test. The hardware lane still waits on the first part's inventory: its board and firmware, wiring, stop path, and host.
