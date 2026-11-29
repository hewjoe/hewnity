# HEW-ADR-0002: Development model and priorities

Date: 2026-11-28. Status: accepted. It records direction the owner stated on 2026-11-28; the owner approved the wording and the supersessions below on the same date. Validation: this is a working model, not a measured result.

## Context

[HEW-ADR-0001](0001-ros2-first-integration.md) settled that Hewnity builds on ROS 2. The owner has since described how the platform should grow and how it will be built:

- It is inspired by both ROS 2 and MyRobotLab, and it is AI-native.
- It starts with integrations into existing frameworks, builds the value-add interfaces first, and works backwards into the low-level core only when needed.
- Claude Code agents will do most of the building, so the work should parallelize as far as possible.
- It optimizes for intuitive interfaces, composable environments, and efficient use of resources.
- It captures all collectable metrics in a form that supports analysis and training.
- Python is the default language, Node serves front ends, and Rust serves low-level, high-performance components.
- Quality practice includes unit and integration tests, security scanning, linting, and observability.
- GitHub hosts repositories, Actions, issues, pull requests, releases, and the wiki.
- Packaging is chosen per component. The owner knows Docker, uv, nvm, and Nix.

The charter and roadmap were written for one person building one slice at a time. Two of their rules conflict with this direction: "keep one active implementation milestone", and diagnostics that begin with logs and add recording only "to answer demonstrated questions" (HEW-D9).

## Decision

1. **Build from the outside in.** Think of five layers: experience (CLI, UI, agent, voice); platform services (supervision, configuration, profiles, data); integration (ROS 2 actions, topics, ros2_control); drivers and firmware; hardware. New work starts in the top two. Descend one layer only on a recorded trigger: a missing capability, a measured performance need, the maintenance cost of an integration, or a deliberate experiment under ADR-0001 item 4.
2. **AI-native means three things.**
   - Capabilities are self-describing. One typed contract generates the CLI command, the HTTP route, the agent tool, and the documentation.
   - The agent surface is built in the first wave, against virtual targets. Authority over motion is enforced outside the model.
   - Every surface is agent-operable: headless, with machine-readable output, so a coding agent can bring a robot profile up, exercise it, and verify its own change.
3. **Work in parallel; keep two paths serial.** The serial paths are changes to shared contracts and anything that powers a real actuator. Software lanes run concurrently against the contracts, a fake provider, and virtual targets. The hardware lane keeps every gate in the roadmap.
4. **Record by default.** Every capability emits what was commanded and what was observed, tied to the operation ID. Operations are the episode boundary for analysis and training. A metric catalog in the contracts lists what is collected. Camera and audio stay off unless the active profile allows them. Details are in [HEW-ADR-0008](0008-data-recording-and-observability.md).
5. **Languages.** Python is the default. TypeScript on Node is for front ends. Rust is for low-level or high-performance components. Another language appears only inside a framework that requires it: C++ for ROS 2 plugins, Java inside a MyRobotLab integration, C or C++ firmware.
6. **Packaging is chosen per component.** Defaults are in [HEW-ADR-0004](0004-languages-environments-and-packaging.md).
7. **Quality gates are part of done.** Unit tests, integration tests, shared conformance scenarios, lint, type checks, security scanning, and observability apply to every change.
8. **GitHub is the collaboration system.** Decisions, contracts, and specs stay in the repository under review. The wiki holds guides for people using the platform.

## What does not change

- ADR-0001 and the ROS 2-first direction.
- The order of priorities when values conflict: contain physical faults and protect privacy, then reliable operation and diagnosability, then convenience and breadth.
- Every hardware gate in the roadmap, and one hardware slice at a time.
- Principles HEW-P1 to HEW-P13, except as amended below.

## Supersedes

The charter, architecture document, and roadmap were edited on 2026-11-28 to match.

| Earlier text | Became |
|---|---|
| Charter, working process: "Keep one active implementation milestone" | Applies to hardware milestones only |
| HEW-RK6 mitigation: "One active slice" | One golden-path demo that every lane keeps passing, and a cap on concurrent lanes set by the owner's review capacity |
| HEW-D9 working recommendation | Replaced by HEW-ADR-0008 |
| Roadmap: intelligence at M4 | The agent surface and the data plane move into the first software wave, on virtual targets only |
| Roadmap: simulated mobile experiment at M3 | May run in parallel with M1, because it is simulation-only |
| HEW-P6: "New services and languages need a concrete reason" | Unchanged. This ADR is the standing reason for TypeScript in front ends and Rust in low-level components |

## Consequences

- The contracts package is the first deliverable, and reviewing it is the owner's main job early on.
- More structure exists before the first joint moves: contracts, a test kit, CI, and lane boundaries.
- Lanes can produce code faster than one person can review it. The conformance tests do most of the reviewing; the lane cap and small pull requests cover the rest.
- Interfaces built on virtual targets can drift from what hardware does. Evidence labels on every result, and feedback from the hardware lane, are the checks.
- Recording by default raises the privacy stakes. The tiers in ADR-0008 are a precondition, not a follow-up.

## Revisit

Revisit the parallel model if contract changes become frequent enough that lanes spend more time rebasing than building, or if the owner's review queue stays longer than a few days. Revisit outside-in if the first hardware slice shows that an interface assumption was wrong at a layer below.
