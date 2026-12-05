"""The open "To verify" items of HEW-ADR-0003, 0004, and 0005, as repeatable experiments.

Each test states what ros2_control, rclpy, or the environment was seen to do, on the
mock target, with the package versions in pixi.lock. They are facts about software this
project does not own, so a failure after an upgrade is news, not necessarily a bug here.
"""

import asyncio
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

from hewnity_contracts import OperationState
from hewnity_provider_ros2 import Ros2Provider
from provider_ros2_support import (
    RawGraph,
    Ros2MockHarness,
    move,
    ros2_command,
    run,
    until_terminal,
)

ACCEPTED, EXECUTING, CANCELING, SUCCEEDED, CANCELED, ABORTED = 1, 2, 3, 4, 5, 6
CONTROL_PERIOD = 0.01  # the mock controller manager runs at 100 Hz

RIVAL = """\
head_rival_controller:
  ros__parameters:
    type: joint_trajectory_controller/JointTrajectoryController
    joints: [head.rothead]
    command_interfaces: [position]
    state_interfaces: [position]
"""


def _arm(raw: RawGraph, assembly: str) -> None:
    assert raw.set_hardware(assembly, active=True) == (True, "active")
    ok, message = raw.switch(activate=[f"{assembly}_trajectory_controller"])
    assert ok, message


def _wait_for_graph(raw: RawGraph) -> None:
    """Wait until the launch has finished: every controller loaded and configured."""
    expected = {
        "joint_state_broadcaster": "active",
        "head_trajectory_controller": "inactive",
        "leftArm_trajectory_controller": "inactive",
    }
    deadline = time.monotonic() + 45
    while {name: state for name, (state, _) in raw.controllers().items()} != expected:
        assert time.monotonic() < deadline, "the mock graph did not come up"
        raw.spin(0.1)


# HEW-ADR-0003, item 1


def test_adr_0003_1_a_claimed_command_interface_cannot_be_claimed_again(
    harness: Ros2MockHarness, raw: RawGraph, tmp_path: Path
) -> None:
    harness.launch()
    _wait_for_graph(raw)
    parameters = tmp_path / "rival.yaml"
    parameters.write_text(RIVAL, encoding="utf-8")
    subprocess.run(  # noqa: S603 - a fixed command, no shell
        [
            ros2_command(),
            "run",
            "controller_manager",
            "spawner",
            "head_rival_controller",
            "--inactive",
            "--param-file",
            str(parameters),
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )
    _arm(raw, "head")

    strict = raw.switch(activate=["head_rival_controller"])
    best_effort = raw.switch(activate=["head_rival_controller"], strict=False)
    controllers = raw.controllers()

    for ok, message in (strict, best_effort):
        assert not ok
        assert "'head.rothead/position' is currently claimed by another controller" in message
    assert controllers["head_rival_controller"] == ("inactive", [])
    state, claimed = controllers["head_trajectory_controller"]
    assert state == "active"
    assert sorted(claimed) == ["head.neck/position", "head.rothead/position"]


# HEW-ADR-0003, item 2


def test_adr_0003_2_the_operation_id_is_the_goal_uuid(
    harness: Ros2MockHarness, raw: RawGraph
) -> None:
    async def body(provider: Ros2Provider) -> None:
        await asyncio.to_thread(raw.watch_status, "head")
        await provider.arm("head")
        request = move({"head.rothead": 0.2})

        # The status topic keeps one message, so the observer has to listen during the move.
        listening = asyncio.create_task(asyncio.to_thread(raw.spin, 1.5))
        await provider.submit(request)
        final = await until_terminal(provider, request.operation_id)
        await listening

        # An independent subscriber to the controller's status topic sees the same ID.
        seen = {goal_id for goal_id, _ in raw.statuses["head"]}
        assert final.state is OperationState.COMPLETED
        assert seen == {request.operation_id}
        assert raw.status_codes("head", request.operation_id) == [EXECUTING, SUCCEEDED]

    run(harness, body)


# HEW-ADR-0003, item 3


def test_adr_0003_3_a_cancelled_trajectory_holds_position_and_keeps_its_controller_active(
    harness: Ros2MockHarness, raw: RawGraph
) -> None:
    harness.launch()
    _wait_for_graph(raw)
    _arm(raw, "head")
    speed = 0.25
    goal_id = uuid4()
    handle = raw.send_goal("head", {"head.rothead": 1.0}, 1.0 / speed, goal_id)
    assert handle.accepted
    raw.spin(1.0)

    cancel_sent = time.monotonic()
    return_code = raw.cancel(handle)
    status, error_code, _ = raw.result(handle)
    raw.spin(1.0)

    before = [p["head.rothead"] for t, p in raw.samples if t <= cancel_sent]
    after = [p["head.rothead"] for t, p in raw.samples if t > cancel_sent]
    held = after[-1]
    state, claimed = raw.controllers()["head_trajectory_controller"]
    assert return_code == 0
    assert (status, error_code) == (CANCELED, 0)
    assert raw.status_codes("head", goal_id) == [EXECUTING, CANCELING, CANCELED]
    # It stops within a few control cycles, with no ramp: the position it holds is where
    # the joint was when the cancel arrived, and one more cycle of motion is stepped back.
    step = speed * CONTROL_PERIOD
    assert 0.0 < held < 1.0
    assert abs(held - before[-1]) <= 3 * step
    assert max(after) - held <= 3 * step
    assert after[-50:] == [held] * 50, "the joint was still moving a second after the cancel"
    # The controller stays active and goes on commanding the held position.
    assert state == "active"
    assert sorted(claimed) == ["head.neck/position", "head.rothead/position"]


# A finding behind HEW-ADR-0003, item 4 ("disarmed is inactive")


def test_adr_0003_4_an_inactive_hardware_component_does_not_stop_its_controller(
    harness: Ros2MockHarness, raw: RawGraph
) -> None:
    harness.launch()
    _wait_for_graph(raw)

    # A controller cannot start on inactive hardware, and an inactive controller takes no goal.
    refused = raw.switch(activate=["head_trajectory_controller"])
    assert refused == (
        False,
        "Could not switch controllers since prepare command mode switch was rejected.",
    )
    assert not raw.send_goal("head", {"head.rothead": 0.5}, 1.0).accepted

    # But hardware set inactive under a running controller does not stop the motion.
    _arm(raw, "head")
    handle = raw.send_goal("head", {"head.rothead": 0.5}, 2.0)
    raw.spin(0.5)
    assert raw.set_hardware("head", active=False) == (True, "inactive")
    midway = raw.position("head.rothead")
    status, _, _ = raw.result(handle)

    assert 0.0 < midway < 0.5
    assert status == SUCCEEDED
    assert raw.position("head.rothead") == 0.5, "the joint did not go on to the target"
    assert raw.hardware()["head"] == "inactive"
    assert raw.controllers()["head_trajectory_controller"][0] == "active"


# HEW-ADR-0004, items 1 and 2


def test_adr_0004_the_environment_is_python_3_12_on_ros_2_jazzy() -> None:
    assert sys.version_info[:2] == (3, 12)
    assert os.environ["ROS_DISTRO"] == "jazzy"
    assert importlib.util.find_spec("rclpy") is not None


# HEW-ADR-0005


def _probe_report(output: str) -> dict[str, object]:
    lines = [line[line.index("{") :] for line in output.splitlines() if '"node"' in line]
    assert len(lines) == 1, f"expected one report line in:\n{output}"
    return json.loads(lines[0])


def test_adr_0005_a_plain_python_package_runs_as_a_node(harness: Ros2MockHarness) -> None:
    harness.launch()

    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "hewnity_provider_ros2.probe",
            "--ros-args",
            "-r",
            "__node:=direct_probe",
            "-p",
            "wait_seconds:=45.0",
        ],
        capture_output=True,
        text=True,
        timeout=90,
    )

    assert done.returncode == 0, done.stderr
    assert _probe_report(done.stdout) == {
        "node": "/direct_probe",
        "wait_seconds": 45.0,
        "joints": ["head.neck", "head.rothead", "leftArm.bicep"],
    }


def test_adr_0005_a_plain_python_package_starts_from_a_launch_file(
    harness: Ros2MockHarness,
) -> None:
    harness.launch()

    done = subprocess.run(  # noqa: S603 - a fixed command, no shell
        [ros2_command(), "launch", str(Path(__file__).parent / "probe.launch.py")],
        capture_output=True,
        text=True,
        timeout=90,
    )

    # Launch gave the node its name and its parameter, with no ament package involved.
    assert done.returncode == 0, done.stdout + done.stderr
    assert _probe_report(done.stdout) == {
        "node": "/launched_probe",
        "wait_seconds": 20.0,
        "joints": ["head.neck", "head.rothead", "leftArm.bicep"],
    }
