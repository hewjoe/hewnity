# hewnity-contracts

The shared schemas every lane builds against: capabilities, operations, observations, the provider interface, the profile manifest, and the metric catalog. It depends only on Pydantic. Decisions behind it: [HEW-ADR-0003](../../docs/decisions/0003-runtime-shape-and-integration-mechanism.md), [0007](../../docs/decisions/0007-virtual-targets-and-simulation.md), and [0008](../../docs/decisions/0008-data-recording-and-observability.md).

Status: version 0.1.0, written 2026-11-28, awaiting the owner's review. Only the fake provider in `hewnity-testkit` implements it so far.

## Vocabulary

| Term | Meaning | Type |
|---|---|---|
| Robot | One physical or virtual machine with a stable ID, such as `inmoov-joe` | `RobotId` |
| Assembly | A logical body part, such as `head`. Arming is per assembly | `AssemblyName` |
| Joint | `assembly.joint`, such as `head.rothead`. MyRobotLab names are kept | `JointName` |
| Capability | A named operation with typed arguments, such as `joint.move` | `CapabilitySpec` |
| Principal | Who is asking: `operator:joe`, `agent:conversation`, `teleop:gamepad` | `PrincipalId` |
| Operation | One request and its outcome. Its ID is the ROS 2 goal UUID | `OperationRequest`, `OperationEvent` |
| Value kind | measured, commanded, estimated, simulated, or unknown | `ValueKind` |
| Observation | A timestamped value with unit, kind, and source | `Observation` |
| Provider | What executes operations for a robot | `Provider` |
| Target | fake, mock, sim, hardware, or replay | `Target` |
| Profile | The manifest that composes a robot you can bring up | `Profile` |
| Metric | An entry in the reviewed list of what is collected | `MetricSpec` |

## Operation states

```text
(start) ─► accepted ─► running ─► completed
   │          │           │
   │          ├───────────┴─► cancelling ─► cancelled
   │          │
   ├► rejected   refused before dispatch, with a reason code
   └► expired    the validity window passed before execution

failed and outcome_unknown can follow accepted, running, or cancelling.
```

`accepted`, `running`, `cancelling`, `completed`, `cancelled`, and `failed` map one-to-one to ROS 2 goal states. `rejected`, `expired`, and `outcome_unknown` are Hewnity's additions.

## Choices made here that the sketches left open

Each is a default the owner can overturn in review.

| Question | Choice |
|---|---|
| Units | Radians, metres, and seconds in every contract. Surfaces convert |
| What is armed | An assembly |
| Resubmitting an operation ID | Returns the current state; never executes twice |
| Two operations on one joint | The second is rejected with `resource_busy`. No blending, no preemption |
| A completed operation | Must say what kind of evidence supports it |
| A virtual target | May only claim `simulated` evidence. The model refuses anything else |
| Mobile capability | `navigation.go_to` is defined to prove the envelope is not joint-shaped. Nothing implements it |

## Changing a contract

A contract change is its own pull request with an ADR and a bump of `CONTRACT_VERSION`. Run `just schemas` to regenerate `schemas/`; the diff there is what reviewers read.
