# hewnity-provider-ros2

The ROS 2 implementation of `hewnity_contracts.Provider`. A `joint.move` becomes a `FollowJointTrajectory` goal whose goal UUID is the operation ID, sent to the joint trajectory controller of the joint's assembly. Arming is the ros2_control lifecycle: an assembly is one hardware component and one trajectory controller, armed when both are `active`. Operation states come from the goal status, and positions from `/joint_states`. This slice runs on the `mock` target only (ros2_control mock hardware), so every value it reports is labelled `simulated`. Decisions behind it: [HEW-ADR-0003](../../docs/decisions/0003-runtime-shape-and-integration-mechanism.md), [0004](../../docs/decisions/0004-languages-environments-and-packaging.md), [0005](../../docs/decisions/0005-repository-layout-and-lanes.md), and [0007](../../docs/decisions/0007-virtual-targets-and-simulation.md).

Status: version 0.1.0, written 2026-11-29 and last tested 2026-12-05. Tested on macOS on Apple silicon under pixi, with ROS 2 Jazzy, ros2_control 4.49.0, and ros2_controllers 4.43.0. Not run on Linux, in Docker, in CI, or against hardware.

## Running it

This package needs ROS 2, which the uv environment does not have. `just check` skips it. Use the pixi environment and the ROS recipes in the root `justfile`:

```
just ros-setup      # create the pixi environment from pixi.lock (about 1.2 GB, about a minute)
just ros-check      # lint, type check, and tests
just ros-test -k cancel   # some tests; extra arguments go to pytest
```

The tests start and stop their own ROS 2 graph for each test. Each run picks its own `ROS_DOMAIN_ID` (set `HEWNITY_TEST_ROS_DOMAIN_ID` to choose it), keeps discovery on this host, and writes ROS logs to a temporary `ROS_HOME`.

To bring the mock target up by hand and connect to it:

```python
from pathlib import Path
from hewnity_provider_ros2 import JointConfig, Ros2Provider
from hewnity_provider_ros2.mock import MOCK_LAUNCH_FILE, write_mock_config

joints = [JointConfig("head.rothead", -1.0, 1.0), JointConfig("head.neck", -1.2, 1.2)]
config = write_mock_config(Path("mock"), "inmoov-joe", joints)
print("pixi run ros2 launch", MOCK_LAUNCH_FILE, *config.launch_arguments())  # run this first

provider = Ros2Provider(robot_id="inmoov-joe", joints=joints)
await provider.start()  # waits for the graph, then leaves every assembly disarmed
await provider.arm("head")  # hardware component active, then its controller
```

`pixi run python -m hewnity_provider_ros2.probe` reports whether a graph is publishing joint states.

## How it maps to ROS 2

| Hewnity | ROS 2 |
|---|---|
| Assembly `head` | Hardware component `head` and controller `head_trajectory_controller` |
| Joint `head.rothead` | Joint `head.rothead`. Names are not mapped; the dot is accepted everywhere it was tried |
| Armed, disarmed | Hardware and controller both `active`; both `inactive` |
| Operation ID | Goal UUID of `/head_trajectory_controller/follow_joint_trajectory` |
| `accepted`, `running`, `cancelling`, and the end states | Goal status, through `state_from_goal_status` |
| `rejected`, `expired` | Decided by the provider before a goal is sent |
| `outcome_unknown` | No joint state for one second, or no answer from the controller manager |

Three things differ from the fake provider, and each is reported in the pull request:

- One assembly runs one operation at a time. The trajectory controller replaces its goal when it accepts a new one, so a second move is refused with `resource_busy` even when it names another joint of the same assembly.
- One move cannot span assemblies. It is refused with `unsupported`.
- Disarming deactivates the controller before the hardware. On ros2_control 4.49.0, a hardware component set `inactive` under an active controller keeps moving.

`rclpy` runs on its own thread with its own context and node. The provider's state lives on the asyncio thread; the two meet only in `_ros.py`.

## What a pass means

A pass of the conformance scenarios against the mock target establishes that the provider keeps the contract on a real ROS 2 graph: the controller manager, a joint trajectory controller, the action protocol, and DDS discovery on one host.

It does not establish anything about physics, timing, or load. Mock hardware copies each commanded position to the joint's state, so a move always arrives, exactly, and nothing ever stalls. It says nothing about real hardware, a no-feedback servo, a second host, or Linux. The stalled-joint scenario is skipped here, because the mock cannot hold one joint still.
