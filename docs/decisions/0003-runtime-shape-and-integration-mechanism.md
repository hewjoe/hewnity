# HEW-ADR-0003: Runtime shape, integration mechanism, and transport

Date: 2026-11-28. Status: accepted by the owner on 2026-11-28. It closes HEW-D2, HEW-D3, and HEW-D12. Validation: the provider interface and the operation states exist in the contracts package. The ROS 2 mapping for `joint.move` runs against mock hardware on macOS; nothing has run on Linux or on hardware. See the verification notes at the end: items 1 to 3 under "To verify" are answered, and decision item 4 needs amending.

## Context

[HEW-ADR-0001](0001-ros2-first-integration.md) left the integration mechanism open among a programmatic facade, a plugin ecosystem, and a ROS-native application layer, to be compared in an M1 experiment. While it stays open, every lane waits on that one experiment.

Several concepts the [architecture document](../planning/03-architecture-and-decisions.md) defines in the abstract already exist in ROS 2:

| Hewnity concept | ROS 2 mechanism |
|---|---|
| Operation states and cancellation | Action goals: accepted, executing, canceling, succeeded, canceled, aborted ([GoalStatus](https://docs.ros.org/en/jazzy/p/action_msgs/msg/GoalStatus.html)) |
| Disarmed but observable | A ros2_control hardware component in the `inactive` state: states readable, command interfaces unavailable ([hardware components](https://docs.ros.org/en/jazzy/p/hardware_interface/doc/hardware_components_userdoc.html)) |
| One writer per actuator | Controller manager claiming of command interfaces ([controller manager](https://control.ros.org/jazzy/doc/ros2_control/controller_manager/doc/userdoc.html)) |
| Base command arbitration and expiry | [twist_mux](https://index.ros.org/p/twist_mux/): priorities, per-input timeouts, lock topics |
| A hardware driver written in Python | [joint_state_topic_hardware_interface](https://docs.ros.org/en/jazzy/p/joint_state_topic_hardware_interface): a pair of JointState topics stands in for the hardware |

## Decision

1. **ROS-native below the line.** Execution, actuator ownership, lifecycle, and robot-side transport are ROS 2 mechanisms. Hewnity does not reimplement them.
2. **A thin Python layer above the line.** It holds the contracts, the supervisor, and the surfaces. The supervisor authenticates the principal, checks permission and validity, and owns the operation record.
3. **An operation is a ROS 2 action goal.** The operation ID is the goal UUID. Hewnity uses the action states and adds three that ROS 2 lacks:
   - `rejected`: refused before dispatch, with a reason code.
   - `expired`: the validity window passed before execution.
   - `outcome_unknown`: the connection or process was lost during execution.
4. **Arming is the hardware lifecycle.** Disarmed is `inactive`; armed is `active`.
5. **The mechanism is a programmatic provider interface with explicit adapters.** The interface is defined in the contracts package. Providers load in-process and are found through Python entry points. This is not a plugin framework: no capability negotiation, no sandbox, no third-party marketplace.
6. **The boundary is a package, not a process.** Only the ROS provider package imports `rclpy`. The supervisor runs inside the ROS environment when it uses that provider, and in plain Python when it uses the fake provider.
7. **Standard ROS 2 interfaces only.** Use `control_msgs` FollowJointTrajectory, `sensor_msgs` JointState, `geometry_msgs` TwistStamped, `nav2_msgs` NavigateToPose, and `diagnostic_msgs`. A custom message or action needs an ADR. Hewnity's own fields (principal, validity, evidence) live in the operation record, keyed by the goal UUID.
8. **No Hewnity bus.** The robot graph uses the ROS 2 middleware, with the default implementation to start. Surfaces reach the supervisor over HTTP, with a streaming channel for progress and state.

## Alternatives

| Alternative | Why not now | Adopt when |
|---|---|---|
| A separate bridge process with an RPC protocol | More isolation, but another protocol and process to maintain | The supervisor must run on a host with no ROS installation |
| A full plugin framework | Its packaging and lifecycle machinery has no second user yet | Someone outside the project ships a provider |
| Custom ROS messages carrying principal and validity | Brings a compiled message build into every lane | Native ROS tools need to see those fields |
| `rmw_zenoh` as the middleware | Needs a router process; no multi-host need yet | The robot and the workstation are separate hosts on Wi-Fi |

## Consequences

- Lanes other than the ROS provider need no ROS installation, so their tests are fast and run anywhere.
- A native ROS tool can still send a goal straight to a controller, which bypasses supervision. On a trusted local graph the supervisor detects goals it did not issue and reports them as unsupervised. Preventing them needs network isolation or ROS 2 security, and is deferred.
- A no-feedback servo driven through the topic-based hardware interface reports its commanded position as state. The provider must label it `commanded`, never `measured`.

## To verify in the first provider task

1. The controller manager refuses a second controller that claims an already claimed command interface. I found this stated in a community guide, not in the official documentation.
2. An `rclpy` action client can choose the goal UUID, so the operation ID and goal ID are the same value.
3. What the joint trajectory controller does on cancel, and whether that suits a gravity-loaded joint.
4. The added latency of the topic-based hardware path.

## Revisit

Revisit when a second real provider (MyRobotLab or custom) exists, when a custom message is needed, or when a measurement in item 4 exceeds what the first part tolerates.

## Verification notes

Added after acceptance. These record what was checked and when; they do not change the decision.

- **2026-12-05, the ROS 2 provider on the mock target.** From the provider lane (pull request #8): ros2_control 4.49.0 and ros2_controllers 4.43.0 under pixi on macOS arm64. Each item below has a test in `packages/provider-ros2/tests/test_verification.py`, and those tests passed again in review.
  - **To verify 1: confirmed.** With one trajectory controller active, activating a second on the same joint failed in both strict and best-effort mode: the command interface "is currently claimed by another controller".
  - **To verify 2: confirmed.** `ActionClient.send_goal_async` accepts a goal UUID, and an independent subscriber on the controller's status topic saw the operation ID.
  - **To verify 3: measured on mock hardware.** On cancel the controller holds the position it had when the cancel arrived, with no ramp, and stays active. Mock hardware has no load, so whether this suits a gravity-loaded joint is still open.
  - **To verify 4: not done.** The topic-based hardware path was out of scope.
- **2026-12-05, decision item 4 is not sufficient as written.** Setting a hardware component `inactive` under an active, executing controller returned success, left the controller active with its interfaces claimed, and the mock joint ran on to its target. The provider therefore treats an assembly as armed only when the hardware component **and** its controller are active, and disarms by deactivating the controller first. Item 4 needs amending by a later ADR, together with the contract: `ArmState` has no value for a half-armed assembly. What a real driver does while inactive is not shown by mock hardware.
- **2026-12-05, two consequences found.**
  - One goal goes to one controller, so one operation covers one assembly. The provider refuses a move across assemblies, and a second operation on a busy assembly even for another joint.
  - Only the provider can see a goal that another ROS client sends to a controller, and the `Provider` interface has no way to report it. The provider logs a warning. The consequence above that "the supervisor detects goals it did not issue" is not implemented.
