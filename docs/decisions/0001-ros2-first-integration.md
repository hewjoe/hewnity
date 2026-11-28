# HEW-ADR-0001: ROS 2 first, incremental capability integration

Date: 2026-11-09. Status: accepted direction, based on the owner's clarification on this date. Implementation and compatibility remain unverified. Integration mechanism: open for research and discussion.

## Context

The original research favored a custom Python platform with ROS 2 as an optional peripheral. The first planning draft retained that emphasis and delayed ROS 2 execution until a mobile-robot experiment. The owner clarified that Hewnity should be compatible with ROS 2 and lean heavily on it from the beginning, while allowing other platforms and custom capabilities to contribute where useful.

The first useful outcome remains reliable control of one InMoov part. The platform should support ongoing operation and validation while individual capabilities evolve.

## Decision

1. **ROS 2 is a first-class integration and the default starting point for robotics functionality.** Evaluate and reuse its ecosystem early for the capabilities needed by each slice. Compatibility must be demonstrated through actual integrations, not inferred from a shared transport or model format.
2. **Hewnity adds a coherent platform experience around reusable capabilities.** Candidate differentiators include operator workflows, configuration and calibration, consistent supervision and diagnostics, and embodied interaction. Reuse underlying implementations instead of assuming Hewnity must recreate them.
3. **Other platforms can provide capabilities through the same integration model.** MyRobotLab is a candidate integration that may remain useful alongside ROS 2. Integrating MyRobotLab's application API is distinct from writing a direct MrlComm firmware client. A preference for Python in Hewnity does not prohibit a Java runtime inside an optional MyRobotLab integration.
4. **Custom implementations are welcome for a material performance or functionality benefit, or for deliberate experimentation and learning.** They can be ROS 2 components or independently implemented capabilities with explicit mappings. Experimentation does not require a prior benchmark win; replacing a working implementation requires validation of the behavior on which its consumers depend.
5. **Replace capabilities incrementally.** Keep application-facing contracts stable where their meaning is unchanged, expose provider-specific features explicitly, and version changes when semantics differ. Select implementations per capability or resource group so ROS 2, MyRobotLab, and custom code can coexist without a platform-wide rewrite.
6. **Minimize interruption to use and validation.** Keep the working provider, configuration, and baseline scenarios available during experiments. Validate candidates in isolation, then use a controlled handover and rollback procedure. This is not a promise to hot-swap an active motion controller or replay an interrupted move.

## Deliberately open

A plugin ecosystem, a small programmatic mapping interface, and a ROS-native application layer are all candidates. They can also be combined: a stable interface could later support packaged plugins. This decision does not select a plugin framework, process topology, transport, ROS distribution, or mandatory MyRobotLab dependency.

Research should compare development effort, preservation of ROS semantics and tooling, access to platform-specific features, performance, packaging and version compatibility, fault isolation, and the effort to replace one capability. A minimal experiment should map one operation plus its observations, cancellation, and failure behavior through ROS 2; a second provider or test double should show what is truly shared.

## Consequences for implementation

- Include a real ROS 2 integration in the first software milestone, using a virtual or simulated target before hardware is ready. A mock-only demo cannot establish ROS 2 compatibility.
- Choose where each responsibility lives. Hewnity's supervision should coordinate with underlying execution and lifecycle controls; it should not introduce competing controllers or duplicate every subsystem's state machine.
- Define compatibility for the supported subset: interface/schema versions, names and units, frames and timestamps, operation/goal IDs, progress, cancellation, results, errors, startup, and recovery. Record the tested ROS distribution, packages, and provider versions.
- Native tools and advanced interfaces remain usable within explicit ownership and permissions. Do not reduce all functionality to a lowest-common-denominator API or silently bypass supervision through a second command path.
- Separate common behavioral tests from provider-specific tests. Record the active provider and revisions with each validation run, so a replacement can be compared to the previous baseline.
- Before transferring physical control, finish or cancel affected work, confirm the resource's state, release the old writer, and explicitly activate the new one. If any step is uncertain, remain stopped/disarmed and use the documented recovery path. Rollback also requires a controlled handover.

## Supersession and revisit

This direction supersedes the historical recommendation of a custom core with ROS 2 only as a peripheral, the first draft's optional/later ROS 2 posture, and the blanket exclusion of Java where that would prevent a MyRobotLab integration. The historical research remains evidence to evaluate, not current project policy.

Revisit specific provider and integration choices when measured behavior, required capabilities, maintenance cost, or experiments justify a change. Such changes do not inherently require replacing Hewnity's shared workflows or abandoning ROS 2 compatibility.

See the [architecture and open decisions](../planning/03-architecture-and-decisions.md) and [milestone plan](../planning/04-use-cases-risks-and-roadmap.md).
