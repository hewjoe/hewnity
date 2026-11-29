from pathlib import Path

from check_boundaries import violations


def _package(root: Path, lane: str, files: dict[str, str]) -> None:
    package_dir = root / "packages" / lane
    package_dir.mkdir(parents=True)
    (package_dir / "pyproject.toml").write_text("[project]\nname = 'x'\n")
    for relative, source in files.items():
        path = package_dir / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source)


def test_allowed_imports_pass(tmp_path: Path) -> None:
    _package(
        tmp_path,
        "core",
        {
            "src/hewnity_core/app.py": "import hewnity_contracts\nfrom hewnity_core import x\n",
            "tests/test_app.py": "from hewnity_testkit import FakeHarness\n",
        },
    )
    _package(tmp_path, "provider-ros2", {"src/hewnity_provider_ros2/node.py": "import rclpy\n"})

    assert violations(tmp_path) == []


def test_sideways_import_is_reported(tmp_path: Path) -> None:
    _package(tmp_path, "core", {"src/hewnity_core/app.py": "from hewnity_data import recorder\n"})

    assert violations(tmp_path) == [
        "packages/core/src/hewnity_core/app.py: lane 'core' must not import hewnity_data"
    ]


def test_testkit_outside_tests_is_reported(tmp_path: Path) -> None:
    _package(tmp_path, "core", {"src/hewnity_core/app.py": "import hewnity_testkit\n"})

    assert len(violations(tmp_path)) == 1


def test_ros_import_outside_ros_lanes_is_reported(tmp_path: Path) -> None:
    _package(tmp_path, "core", {"src/hewnity_core/app.py": "import rclpy.node\n"})

    assert violations(tmp_path) == [
        "packages/core/src/hewnity_core/app.py: only ROS lanes may import rclpy"
    ]
