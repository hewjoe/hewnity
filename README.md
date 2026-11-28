# Hewnity

Hewnity is a planned robotics platform for an InMoov humanoid, a Spot Micro robot dog, small indoor rovers, and RC cars on private land.

**Think big, start small, scale fast.** The first useful outcome is reliable control of one InMoov part. The longer-term aim is to reuse configuration, supervision, interfaces, observability, and intelligence across different robots.

**ROS 2 is a first-class foundation for Hewnity.** Early work should lean heavily on ROS 2 and its ecosystem, with Hewnity providing shared workflows and capability interfaces. MyRobotLab is another candidate integration. Custom capabilities can add functionality, improve performance, or support experimentation while preserving compatibility with ongoing use and validation.

The integration mechanism remains open: a plugin ecosystem, a programmatic mapping interface, a ROS-native application layer, or a combination. The aim is to replace individual capabilities with minimal interruption and retain a validated working implementation during development. This direction is recorded in [HEW-ADR-0001](docs/decisions/0001-ros2-first-integration.md).

## Start here

| Document | Purpose |
|---|---|
| [Review of the existing work](docs/planning/01-review.md) | Strengths, gaps, corrections, and alternatives |
| [Charter and principles](docs/planning/02-charter-and-principles.md) | Purpose, scope, values, design goals, and working process |
| [Architecture and decision register](docs/planning/03-architecture-and-decisions.md) | Proposed boundaries, important contracts, technology options, and unresolved decisions |
| [ROS 2 integration direction](docs/decisions/0001-ros2-first-integration.md) | Accepted intent: ROS 2 first, other platform integrations, and incremental custom capabilities |
| [Use cases, risks, and roadmap](docs/planning/04-use-cases-risks-and-roadmap.md) | Observable outcomes, failure cases, mitigations, and milestone gates |
| [Research archive](research/README.md) | The earlier MyRobotLab replacement research and its sources |

## Status and authority

As of **2026-11-09**, this repository contains research and planning, not an implemented robotics runtime. The owner's scope, first priority, and ROS 2 integration direction are confirmed. Detailed architecture and technology choices remain **proposals for discussion**; the earlier research recommendations do not automatically become accepted decisions.

New project documentation and implementation belong in this repository. The sibling [inmoov-memory design](../inmoov-memory/README.md) supplies useful memory, privacy, and evaluation work. Links to that folder require the shared workspace; its existing decisions have not automatically become Hewnity decisions.

Use the distilled material in `research/` before reading `myrobotlab/`, `mrlcomm/`, or `InMoov2/`. Revisit original source only for a specific unresolved question, such as implementing the exact firmware protocol on an inventoried board.

The next planning step is to identify the first part and its hardware conditions, then specify the first ROS 2 integration path and the capability mapping needed for reliable control. Compare integration mechanisms using that concrete slice and the milestone gates in the roadmap.
