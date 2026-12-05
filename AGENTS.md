# AGENTS.md

Operating manual for any coding agent (Claude Code, Codex, or a person) working in this repo. Read it before changing anything. `CLAUDE.md` imports it.

This file states rules. Reasons and alternatives live in `docs/decisions/`. When an accepted ADR changes a rule, update this file in the same pull request.

## What this repo is

Hewnity is a robotics platform for personal robots: an InMoov humanoid first, then a Spot Micro, small indoor rovers, and RC cars on private land. It is inspired by ROS 2 and MyRobotLab. It builds on existing frameworks and adds the layer they lack: one way to configure, operate, observe, and converse with a robot, and to record what it does for analysis and training.

Status on 2026-12-05: HEW-ADR-0001 to 0008 are accepted, and 0009 is proposed. Five packages exist: `contracts`, `testkit`, `core` (the supervisor), `provider-ros2` (tested against mock hardware on macOS), and `data` (the recorder). Nothing wires them into one program yet: there is no command line, no HTTP API, and no run on Linux or on hardware. The repository is public at `github.com/hewjoe/hewnity`, and CI runs `just check` on every push and pull request. Do not assume a command, package, or workflow exists until this file lists it.

Read in this order: `README.md`, then `docs/decisions/` (accepted ADRs govern; proposed ADRs are drafts), then `packages/contracts/README.md` for the vocabulary. `research/` is a dated archive from 2026-10-17, not policy.

## Intent

1. **ROS 2 first.** Reuse ROS 2 for execution, hardware access, and transport from the first slice. MyRobotLab is a candidate provider. (HEW-ADR-0001, accepted.)
2. **Interfaces first, core last.** Build the value-add surfaces (operator CLI and UI, agent tools, configuration, data) on existing frameworks. Replace a lower layer only for a recorded reason: a missing capability, a measured performance need, maintenance cost, or a deliberate experiment.
3. **AI-native.** Every capability describes itself in a machine-readable contract, so people, programs, and language-model agents use the same operations. Every surface is also usable by an agent with no screen: JSON output, stable exit codes, headless runs.
4. **Record by default.** Capabilities emit what was commanded and what was observed, tied to an operation ID, in a form that can be analysed and exported for training.
5. **Parallel by default.** Work proceeds in independent lanes against shared contracts and virtual targets. Only contract changes and powered hardware are serial.
6. **Think big, start small, scale fast.** The first useful outcome is reliable control of one InMoov part.

Items 2 to 5 come from HEW-ADR-0002, accepted on 2026-11-28.

When goals conflict, the order is: contain physical faults and protect privacy; then reliable operation and diagnosability; then development convenience and feature breadth.

## Ground rules

What the platform must always do. Code you write preserves these.

1. Starting, restarting, reconnecting, or reloading configuration never moves an actuator. Pending motion is never replayed.
2. One writer per actuator. Reject contention; do not blend. No second command path that bypasses supervision.
3. Accepted is not done. An operation reports accepted, running, and a terminal outcome, with the evidence for that outcome. When the outcome cannot be established, report it as unknown.
4. Say what kind of value it is: measured, commanded, estimated, simulated, stale, or unknown. A simulated value must never look like a hardware measurement.
5. Stop, status, and manual control work with no internet, no language model, and no memory service.
6. A language model never holds motion authority. Limits, permissions, and the stop path are enforced outside it, and no tool lets an agent raise its own limits.
7. Physical units are explicit: metres, radians, and seconds internally, converted at the edges.
8. Camera, microphone, and other personal data are not recorded, logged, or sent off the network unless the active profile allows it. Tests use synthetic people and conversations.

How to work.

9. Agents do not power, arm, or command real hardware. Develop against the fake, mock, and simulated targets. The owner runs hardware tests from a written procedure.
10. Stay in your lane: change only the package you were assigned. Shared contracts change through an ADR and a version bump, in their own pull request, before the code that depends on them.
11. Write an ADR before adding a language, a service, a datastore, or a custom ROS message, and before changing a contract or a rule in this file. Routine choices inside a package need none.
12. Report what was actually tested. "Passes against the fake provider" is not "works with ROS 2", and neither is "works on the robot".
13. Secrets never enter the repo, logs, fixtures, or recordings.
14. Do not vendor InMoov meshes (CC BY-NC) or GPL or AGPL code and models. The project licence is undecided (HEW-D11); ask before adding a dependency that is not MIT, BSD, or Apache-2.0.
15. Ask the owner before any action that is public, costs money, or cannot be undone: creating a repository or changing its visibility, publishing a release or package, creating or deleting cloud resources, force-pushing, deleting branches, or closing someone else's issue.

## Languages and packaging

| Use | Language | Notes |
|---|---|---|
| Platform code (the default) | Python 3.12 | `uv`, Pydantic v2 with `extra="forbid"` on contract models, `ruff`, `pytest`, type-checked |
| Front ends | TypeScript on Node | Node version pinned in `.nvmrc` |
| Low-level or high-performance components | Rust | Where the component is inherently low-level (device protocols, servo buses, codecs) or a measurement shows Python is too slow |
| Inside an integrated framework | That framework's language | C++ for ROS 2 plugins, Java inside a MyRobotLab integration, C or C++ firmware. Prefer an existing plugin to writing one |

Packaging is chosen per component (HEW-ADR-0004): `uv` for pure-Python packages; `pixi` with RoboStack for anything that imports ROS 2 on a development machine; Docker images for CI and the robot; `nvm` for Node; `cargo` for Rust. Nix is a candidate and is not adopted yet.

## Quality bar

A change is done when all of these hold.

- **Unit tests** cover the new behaviour and its failure cases. They run with no hardware, no network, and no ROS installation unless the package is a ROS package.
- **Integration tests** cover anything that crosses a package or process boundary: a real ROS 2 graph for provider code, and the shared conformance scenarios for every provider.
- **Lint, format, and type checks** pass.
- **Security checks** pass: no secrets, no dependency with a known vulnerability, and static-analysis findings fixed or explained. GitHub Actions are pinned by commit SHA and run with least-privilege permissions.
- **It is observable**: structured logs that carry the operation and trace IDs, metrics that are named in the metric catalog, and no personal data in either.
- **Docs** that describe the changed behaviour are updated in the same change.

Test behaviour and boundaries, not implementation detail. The cases that matter most: ownership, cancellation races, reconnect, expired commands, schema compatibility, unavailable services, and privacy.

## Commands

```
just setup          # create the environment from the lockfile (uv sync --all-packages)
just check          # everything CI runs: lint, types, boundaries, schemas-check, test
just test -k name   # run some tests; extra arguments go to pytest
just format         # apply formatting and safe lint fixes
just schemas        # regenerate the published JSON Schemas after an approved contract change
just ros-setup      # create the ROS 2 environment from pixi.lock (about 1.2 GB)
just ros-check      # lint, type check, and test the ROS packages against the mock target
```

`just check` must pass before a change is done. The recipes are in `justfile`, and each is a plain `uv run` command if `just` is missing. Commands for the UI and Rust do not exist yet; do not invent them. The ROS recipes have been run on macOS on Apple silicon only.

Security scanning runs in CI, in the `security` workflow: gitleaks over the whole history, osv-scanner over the lockfiles, and CodeQL. There is no local command for it yet. A finding that was read and is not a secret goes in `.gitleaksignore` with a comment saying why.

A new directory under `packages/` joins the workspace by itself. Run `just setup` again and commit the changed `uv.lock`; do not edit the root `pyproject.toml` to add a package.

`just check` does not test the ROS packages. Their tests are collected only where `rclpy` can be imported, and they are excluded from the root type check, so a green `just check` or CI run says nothing about ROS 2. A ROS package runs its own lint, type check, and tests in the pixi environment with `just ros-check`, and reports them separately. Those tests start real ROS 2 processes: they set `ROS_HOME` to a temporary directory and choose their own `ROS_DOMAIN_ID`, and so must anything else that starts ROS.

## External tools

These command-line tools are how agents reach systems outside the repo. Reading is free. Changing anything outside the repo follows rule 15.

| Tool | Use it for | Limits |
|---|---|---|
| `git` | Branches, commits, worktrees | Never commit to `main` directly, never force-push a shared branch, never rewrite published history |
| `gh` | Issues, pull requests, Actions runs, releases, wiki | Open and update your own issues and PRs freely. Merging, releasing, and repository settings belong to the owner |
| `aws` | Cloud resources, when a component needs them | No use is defined yet. Read-only calls only, until an ADR names the account, region, and purpose. Never print or store credentials |
| `docker` | Reproducible builds, ROS 2 on Ubuntu, CI parity | Do not push images without the owner |
| `uv`, `npm`, `cargo`, `pixi` | Building and testing | Commit lockfiles. Add a dependency deliberately and say why in the PR |

If a tool is missing, say so. Do not install system software or change global configuration without asking.

## GitHub workflow

GitHub is the home for the repository, Actions, issues, pull requests, releases, and the wiki. The remote is `github.com/hewjoe/hewnity`.

The repository is public. Every commit, branch, issue, pull request, comment, and Actions log can be read by anyone and may be copied before it is deleted. Write nothing there that rules 8 and 13 keep out of the repo, and no detail of the owner's home, network, or accounts.

- One issue per unit of work. Reference it in the branch and the PR.
- Branch names are `<lane>/<short-topic>`. One lane per branch, one worktree per agent.
- Commit subjects are imperative and under 72 characters. The body says why.
- Pull requests are small. Each states what was tested and against which target (fake, mock, sim, hardware), and lists what is deferred.
- CI must pass before merge. The owner merges.
- Releases are tagged from `main`, with notes generated from the merged PRs.
- The wiki holds guides for people using the platform. Decisions, contracts, and specs live in `docs/` under review, and the wiki never overrides them.

## Working in parallel

The layout is set by HEW-ADR-0005. `just check` enforces the import rules.

- A lane owns one directory under `packages/`, `ui/`, or `crates/`. Do not edit outside it, even to fix another lane's bug; open an issue.
- A lane works in its own worktree under `.claude/worktrees/<lane>`, on a branch named for the lane. The main checkout stays on `main`.
- Every package depends on the contracts package. Lanes do not import each other.
- Only ROS packages import `rclpy`. Everything else is plain Python that tests in milliseconds.
- Use standard ROS 2 message types.
- When you run ROS 2 locally, give each worktree its own `ROS_DOMAIN_ID`, or parallel graphs will discover each other.
- Leave no simulator, ROS node, or server running when a task ends.

## Documentation

- `docs/decisions/`: ADRs named `HEW-ADR-NNNN`. An ADR records context, the decision, alternatives, consequences, and when to revisit. Status (proposed, accepted, superseded) and validation (unverified, tested under stated conditions) are separate facts; state both.
- `docs/planning/`: intent, use cases, risks, and sketches. `docs/specs/` and `docs/runbooks/` are created when there is content for them.
- Use the `HEW-` prefix for identifiers and absolute dates.
- Do not add planning or analysis documents unless asked. Prefer a test or a schema to a paragraph.

## What not to touch

- `research/**`: a dated archive. Correct it with a linked note, not by rewriting it.
- Accepted ADRs: supersede one with a new ADR; do not edit the decision.
- The sibling checkouts `myrobotlab/`, `mrlcomm/`, `InMoov2/`, and `inmoov-memory/`: read-only reference. `mrlcomm/` is stale; the live firmware is in `myrobotlab/src/main/resources/resource/Arduino/MrlComm`.
- A real robot's wiring and calibration values, without the owner.
