# HEW-ADR-0007: Virtual targets and simulation

Date: 2026-11-28. Status: accepted by the owner on 2026-11-28. It closes HEW-D7. Validation: the `fake` target exists in `packages/testkit` and passes the conformance scenarios. The other four targets are not implemented.

## Context

Parallel lanes need something to run against that is not the robot. The roadmap already requires a fault-injectable virtual target and a real ROS 2 path in M1. ros2_control ships mock hardware, [`mock_components/GenericSystem`](https://control.ros.org/rolling/doc/ros2_control/hardware_interface/doc/mock_components_userdoc.html), which mirrors commands to state. Its only fault-like option is `disable_commands`, which simulates lost feedback.

## Decision

A profile runs against one of five targets.

| Target | What runs | What a pass establishes | Used for |
|---|---|---|---|
| `fake` | An in-process Python provider with no ROS, and scripted faults: lost connection, late acknowledgement, cancel race, stalled joint | Contract behaviour only | Unit and conformance tests in every lane |
| `mock` | A real ROS 2 graph with ros2_control mock hardware | The ROS 2 integration works; nothing about physics or timing | The provider lane, the golden-path demo, HEW-UC13 |
| `sim` | A real ROS 2 graph with a physics simulator | Model-dependent behaviour, labelled simulated | Rover navigation first; arms and the quadruped later |
| `hardware` | A real ROS 2 graph with a real driver | Measured results under the recorded conditions | Tests the owner runs |
| `replay` | A recording played back read-only | Nothing about the present | Diagnosis, UI development, the data lane |

Rules:

1. Every value from `fake`, `mock`, or `sim` is labelled simulated in every surface and recording.
2. `replay` never writes to an actuator and cannot run in a session where hardware is armed.
3. Fault injection lives in the `fake` provider, because the mock hardware offers almost none.
4. Physics is deferred for the InMoov head. Position servos on a head teach little through physics.
5. The first physics simulation is the rover with Nav2's reference simulation, as a timeboxed experiment.
6. MuJoCo is adopted when a capability needs arm or quadruped dynamics. [MuJoCo Playground](https://playground.mujoco.org/) is the candidate for training a Spot Micro gait.

## Alternatives

| Alternative | Why not now |
|---|---|
| A physics twin of the InMoov from the start | Model conversion and tuning effort before any capability needs it |
| The fake provider only | Would report contract tests as ROS 2 compatibility, which HEW-G9 forbids |
| The mock target only | Cannot inject the faults the M1 acceptance list requires |

## Consequences

- Every lane has a target it can run on a laptop with no robot.
- Test reports must name the target, because a pass means something different on each.
- Two virtual providers (`fake` and the ROS mock) must both pass the conformance scenarios, which is the first real test that the contract is shared.

## To verify

Whether the rover simulation runs acceptably on macOS under pixi. If not, the simulation lane runs in Docker or on a Linux machine.

## Revisit

Revisit when a capability's acceptance test needs dynamics the mock cannot provide, or when the first hardware results disagree with the mock in a way that matters.
