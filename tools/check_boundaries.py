"""Check the import rules between lanes (HEW-ADR-0005).

A package may import itself and `hewnity_contracts`. It may import `hewnity_testkit`
only from its tests. Only the ROS lanes may import ROS 2 modules.
"""

import ast
import sys
from pathlib import Path

ROS_MODULES = frozenset({"rclpy", "rcl_interfaces", "launch", "launch_ros", "ament_index_python"})
ROS_LANES = frozenset({"provider-ros2", "sim", "hw-mrlcomm"})
SHARED = frozenset({"contracts"})
TEST_ONLY = frozenset({"testkit"})


def imported_modules(path: Path) -> set[str]:
    """Return the top-level module names a file imports absolutely."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name.split(".", 1)[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            modules.add(node.module.split(".", 1)[0])
    return modules


def violations(root: Path) -> list[str]:
    """Return one message per import that breaks a lane boundary."""
    found: list[str] = []
    for package_dir in sorted((root / "packages").iterdir()):
        if not (package_dir / "pyproject.toml").exists():
            continue
        lane = package_dir.name
        for path in sorted(package_dir.rglob("*.py")):
            relative = path.relative_to(root)
            in_tests = "tests" in path.relative_to(package_dir).parts
            for module in sorted(imported_modules(path)):
                if module.startswith("hewnity_"):
                    other = module.removeprefix("hewnity_").replace("_", "-")
                    if other == lane or other in SHARED:
                        continue
                    if other in TEST_ONLY and (in_tests or lane in TEST_ONLY):
                        continue
                    found.append(f"{relative}: lane '{lane}' must not import {module}")
                elif module in ROS_MODULES and lane not in ROS_LANES:
                    found.append(f"{relative}: only ROS lanes may import {module}")
    return found


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    found = violations(root)
    for message in found:
        sys.stderr.write(message + "\n")
    if found:
        sys.stderr.write(f"{len(found)} boundary violation(s)\n")
        return 1
    sys.stdout.write("lane boundaries ok\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
