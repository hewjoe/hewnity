# HEW-ADR-0005: Repository layout and lanes

Date: 2026-11-28. Status: accepted by the owner on 2026-11-28. Validation: `packages/contracts`, `packages/testkit`, and the import-boundary check exist, and three lanes have been built in parallel under these rules. The other directories are created by their lanes. See the verification notes at the end.

## Context

[HEW-ADR-0002](0002-development-model-and-priorities.md) calls for parallel lanes worked by separate agents. Agents collide when two of them edit the same files, and they drift when each invents its own names. A layout in which a lane is a directory makes ownership checkable.

## Decision

One repository, laid out as follows.

```text
hewnity/
  AGENTS.md  CLAUDE.md  justfile  pyproject.toml  pixi.toml
  packages/
    contracts/      schemas: capability, operation, observation, profile, metric catalog, error codes
    testkit/        fake provider with fault injection, conformance scenarios, fixtures
    core/           supervisor, HTTP API, command-line tool
    provider-ros2/  rclpy adapter, ros2_control configuration, launch files
    profiles/       manifest loader and composer; up, down, doctor
    data/           recorder, episode index, exporters
    agent/          MCP server, safety classes, evaluation scenarios
    sim/            simulation worlds and the simulated rover experiment
    hw-mrlcomm/     MrlComm codec, emulator, and driver node (the hardware lane)
  ui/               operator UI in TypeScript
  crates/           Rust, created with the first crate
  robots/           families (assemblies, models, worlds) and instances (profiles, wiring, calibration)
  docs/  research/  .github/
```

Rules:

1. **A lane is a directory.** It is also a branch prefix and a worktree. An agent edits only its lane.
2. **Dependencies point at contracts.** Every package may depend on `contracts` and, in tests, on `testkit`. Packages do not import each other. A CI check enforces this.
3. **Three packages may import `rclpy`:** `provider-ros2`, `sim`, and `hw-mrlcomm`. The rest are plain Python.
4. **Contracts change serially.** A contract change is its own pull request, with an ADR and a version bump, merged before the code that needs it.
5. **Names.** Distributions are `hewnity-<name>`; imports are `hewnity_<name>`.
6. **Each package carries** a one-paragraph `README.md`, its tests beside its code, and its own agent rules where it needs them.
7. **Assets with restrictive licences stay out.** `robots/` references meshes and models; it does not contain InMoov meshes.

## Alternatives

| Alternative | Why not now | Adopt when |
|---|---|---|
| One repository per component | Cross-cutting contract changes become multi-repo changes | A component needs its own release cadence or licence |
| A single Python package with subpackages | Nothing stops lanes importing each other | Never, while lanes run in parallel |
| A ROS workspace layout built with colcon | Not needed for Python nodes that use standard messages | A custom message or a C++ plugin is approved; then add a `ros_ws/` directory |

## Consequences

- The first task is the scaffold: this tree, the workspace files, the `justfile`, CI, and the import-boundary check.
- `contracts` and `testkit` must exist before any other lane starts.
- Fixing a bug in another lane means opening an issue, which is slower for one person and safer for many agents.

## To verify in the scaffold task

A plain Python package that imports `rclpy` can run as a node and be started from a launch file in the pixi environment, without being built as an ament package.

## Revisit

Revisit if lanes keep needing changes in each other's directories, which would mean the boundaries are in the wrong place.

## Verification notes

Added after acceptance. These record what was checked and when; they do not change the decision.

- **2026-12-05, the item under "To verify": confirmed.** From the provider lane (pull request #8). `hewnity-provider-ros2` is installed in editable mode through pixi with no ament build. A node in it ran directly with `python -m`, and from a launch file that names the Python executable and module. `ros2 run` and `Node(package=...)` cannot find such a package, because it has no ament index entry.
- **2026-12-05, three lanes ran in parallel.** `core`, `provider-ros2`, and `data` were built at the same time in separate worktrees and touched no shared file except `uv.lock`. Each had to invent a stand-in where a seam has no contract; [HEW-ADR-0009](0009-composition-root-and-seams.md) proposes the remedy.
