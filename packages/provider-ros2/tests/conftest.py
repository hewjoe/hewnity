"""Fixtures for the ROS 2 provider tests: an isolated ROS environment and a graph per test.

Every test run uses its own ROS domain and keeps discovery on this host, so two runs on
one machine (two worktrees, say) do not see each other. ROS logs and the spawner lock go
to a temporary ROS_HOME, not to `~/.ros`.
"""

import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

# The helper module sits beside the tests. See its docstring for why this is needed.
sys.path.insert(0, str(Path(__file__).parent))

from provider_ros2_support import DOMAIN_ID, RawGraph, Ros2MockHarness


def pytest_report_header() -> str:
    return f"ROS_DOMAIN_ID={DOMAIN_ID}, discovery limited to this host"


@pytest.fixture(scope="session", autouse=True)
def ros_environment(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Isolate this run. Applies to rclpy in this process and to every process it starts."""
    patch = pytest.MonkeyPatch()
    patch.setenv("ROS_DOMAIN_ID", str(DOMAIN_ID))
    patch.setenv("ROS_AUTOMATIC_DISCOVERY_RANGE", "LOCALHOST")
    patch.setenv("ROS_HOME", str(tmp_path_factory.mktemp("ros_home")))
    patch.delenv("ROS_LOCALHOST_ONLY", raising=False)
    patch.delenv("ROS_STATIC_PEERS", raising=False)
    yield
    patch.undo()


@pytest.fixture
def mock_harness_factory(tmp_path: Path) -> Iterator[Callable[[], Ros2MockHarness]]:
    """Build harnesses, and stop every graph they started when the test ends."""
    made: list[Ros2MockHarness] = []

    def factory() -> Ros2MockHarness:
        harness = Ros2MockHarness(tmp_path / f"harness-{len(made)}")
        made.append(harness)
        return harness

    yield factory
    for harness in made:
        harness.close()


@pytest.fixture
def harness(mock_harness_factory: Callable[[], Ros2MockHarness]) -> Ros2MockHarness:
    return mock_harness_factory()


@pytest.fixture
def raw() -> Iterator[RawGraph]:
    """A plain ROS 2 client on this run's domain, independent of any provider."""
    client = RawGraph()
    yield client
    client.close()
