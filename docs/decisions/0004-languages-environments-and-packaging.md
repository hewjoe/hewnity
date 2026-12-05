# HEW-ADR-0004: Languages, environments, and packaging

Date: 2026-11-28. Status: accepted by the owner on 2026-11-28. It closes HEW-D5 and selects the ROS 2 distribution. Validation: the `uv` workspace, `justfile`, lint, type, and test checks exist and pass on macOS and in CI. Security scanning runs in CI. The pixi and Docker environments have not been built. See the verification notes at the end.

## Context

The owner's language policy is in [HEW-ADR-0002](0002-development-model-and-priorities.md): Python by default, TypeScript on Node for front ends, Rust for low-level or high-performance components. Packaging is to be chosen per component.

Facts that constrain the choice:

- Development happens on macOS on Apple silicon. The robot's computer is not chosen yet.
- ROS 2 Jazzy is supported to May 2029 on Ubuntu 24.04 with Python 3.12. Lyrical, released 2026-05-22, needs Ubuntu 26.04 and Python 3.14 ([research 04](../../research/04-landscape-ros2-assessment.md)).
- RoboStack publishes ROS 2 as conda packages for macOS arm64 and Linux arm64, installed with pixi ([RoboStack](https://robostack.github.io/GettingStarted.html)). On 2026-11-28 its Jazzy channel had macOS arm64 builds of Nav2. I did not confirm macOS builds of ros2_control, or any Lyrical coverage.
- The sibling `inmoov-memory` repo already uses Python 3.12, `uv`, `ruff`, `pytest`, and `just`.

## Decision

Use ROS 2 **Jazzy** and Python **3.12** everywhere.

| Component | Environment | Why |
|---|---|---|
| Pure-Python packages | A `uv` workspace: one `pyproject.toml` per package, one lockfile | Fast and hermetic, with no ROS installation |
| Packages that import ROS 2, on a development machine | `pixi` with the `robostack-jazzy` channel, installing the same packages in editable mode | Runs ROS 2 natively on macOS and Linux |
| CI and the robot | Docker images built on the official `ros:jazzy` image | Ubuntu 24.04 is the Tier 1 platform; CI matches the robot |
| Front end | Node LTS pinned in `.nvmrc`, TypeScript, `npm` | Matches the owner's tools |
| Rust | A cargo workspace under `crates/`, toolchain pinned in `rust-toolchain.toml`, `maturin` and PyO3 when Python calls a crate | Standard Rust practice |
| Task entry point | One `justfile`, used by people, agents, and CI alike | One place to find commands; matches `inmoov-memory` |

Checks, per language:

| Language | Lint and format | Types | Tests |
|---|---|---|---|
| Python | `ruff` | `pyright` | `pytest` |
| TypeScript | `eslint` | `tsc` | `vitest` |
| Rust | `clippy`, `rustfmt` | compiler | `cargo test` |

Security scanning:

| Concern | Tool |
|---|---|
| Secrets | `gitleaks` in CI and pre-commit; GitHub secret scanning with push protection once the remote exists |
| Vulnerable dependencies | `osv-scanner` over `uv.lock`, `package-lock.json`, and `Cargo.lock`; Dependabot for update pull requests |
| Static analysis | `ruff` security rules; CodeQL if the repository's plan includes code scanning |
| Workflows | Actions pinned by commit SHA; per-job `permissions`; no secrets exposed to pull requests from forks |
| Container images | Scan when the first image is published |

## Alternatives

| Alternative | Strength | Why not now |
|---|---|---|
| Nix for everything | One tool, the strongest reproducibility, and the owner knows it | ROS 2 under Nix on macOS was not evaluated; pixi has confirmed macOS ROS packages. Nix stays a candidate for the robot's host image and for a single development shell |
| Docker for all development | Tier 1 platform everywhere | On macOS it runs in a Linux VM: slower file access, awkward USB serial and simulator windows |
| Lyrical | Supported to 2031; `rclpy.AsyncNode` lowers CPU use | Needs Ubuntu 26.04 and Python 3.14; macOS packages unconfirmed |
| pixi for every package | One environment tool | Ties the pure-Python lanes to conda for no gain |

## To verify in the scaffold task

1. RoboStack Jazzy on macOS arm64 provides `ros2_control`, `ros2_controllers`, `joint_state_topic_hardware_interface`, and `rosbag2` with MCAP storage.
2. RoboStack Jazzy uses Python 3.12.
3. Whether Gazebo is usable on macOS under RoboStack. Research 04 found one report that it is weaker there.

If item 1 fails for a package the first slice needs, the ROS lanes fall back to Docker.

## Revisit

Revisit when the robot's computer and operating system are chosen, when Lyrical's macOS coverage is confirmed, or after a Nix spike if the owner wants one.

## Verification notes

Added after acceptance. These record what was checked and when; they do not change the decision.

- **2026-11-29, CI.** The workflow ran on GitHub for the first time and passed. It covers the pure-Python packages only.
- **2026-11-29, RoboStack channel listing.** `pixi search` on the `robostack-jazzy` channel for `osx-arm64` lists `ros2_control` 4.50.0, `ros2_controllers` 4.43.1 (including the joint trajectory controller and joint state broadcaster), `rosbag2` 0.26.11 with MCAP storage, `twist_mux`, `xacro`, and `navigation2`. Mock hardware ships inside `hardware_interface`, which is listed. `joint_state_topic_hardware_interface` is **not** listed; the older `topic_based_ros2_control` 0.3.0 is. This is a listing, not a run: no pixi environment has been built yet, so items 1 to 3 above stay open until the ROS 2 provider lane reports.
- **2026-11-29, security scanning.** The `security` workflow runs gitleaks, osv-scanner, and CodeQL (Python and workflow files) on every pull request, on pushes to `main`, and weekly. Dependabot is configured for `uv` and GitHub Actions. Three differences from the table above:
  - gitleaks runs as the MIT-licensed command-line tool, downloaded at a pinned version and checked against its published SHA-256. The gitleaks GitHub Action has its own end-user licence, so it is not used.
  - There is no pre-commit hook yet, because gitleaks is not installed on the development machine.
  - GitHub's own secret scanning and push protection were already on, because the repository is public.
- **2026-11-29, first scans, run locally in containers.** gitleaks 8.30.1 over the history on `main` reported one finding, a reference-list line in `research/05` that names a public repository. It is recorded in `.gitleaksignore`. osv-scanner 2.7.1 found no known vulnerability in the 18 packages in `uv.lock`.
- **2026-12-05, the pixi environment.** From the provider lane (pull request #8). `pixi install` took 61 s and the environment is 1.2 GB with 415 packages. The ROS-side lint, type check, and 67 tests run under it on macOS arm64.
  - **To verify 1: yes for `ros2_control` and `ros2_controllers`.** `rosbag2` and the topic-based hardware interface were not installed or tried.
  - **To verify 2: only with a pin.** RoboStack rebuilt its Jazzy channel for Python 3.14 on 2026-10-22. The environment pins the last Python 3.12 build series, which freezes ROS on macOS at its 2026-10 versions (ros2_control 4.49.0, not 4.50.0). In review, ros2_control 4.50 did not solve with Python 3.12. "Python 3.12 everywhere" therefore holds on macOS only on a snapshot that receives no updates. Ubuntu 24.04 is not affected.
  - **To verify 3: not done.**
- **2026-12-05, two gaps in the security table.** osv-scanner does not read `pixi.lock`, so nothing scans the conda packages. And the environment contains 42 packages whose licence mentions GPL or LGPL (none AGPL): development tools and system libraries that ROS pulls in. Nothing is vendored into the repository.
