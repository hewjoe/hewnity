# One entry point for people, agents, and CI. Run `just` to list the recipes.

default:
    @just --list

# Create the environment from the lockfile, with every workspace package installed.
setup:
    uv sync --all-packages

# Lint and check formatting.
lint:
    uv run ruff check .
    uv run ruff format --check .

# Apply formatting and safe lint fixes.
format:
    uv run ruff format .
    uv run ruff check --fix .

# Type-check every package.
types:
    uv run pyright

# Run the tests. Extra arguments go to pytest, for example `just test -k cancel`.
test *args:
    uv run pytest {{ args }}

# Check the import rules between lanes (HEW-ADR-0005).
boundaries:
    uv run python tools/check_boundaries.py

# Regenerate the published JSON Schemas after an approved contract change.
schemas:
    uv run python -m hewnity_contracts.export packages/contracts/schemas

# Fail if the published JSON Schemas differ from the code.
schemas-check:
    uv run python -m hewnity_contracts.export --check packages/contracts/schemas

# Everything CI runs.
check: lint types boundaries schemas-check test

# ---- ROS 2 lanes (HEW-ADR-0004) -------------------------------------------------------
# These run in the pixi environment from pixi.toml, not in the uv environment, and `check`
# does not run them. Tested on macOS on Apple silicon only. Owned by the provider-ros2 lane.

# Create the ROS 2 environment from pixi.lock (about 1.2 GB under .pixi/).
ros-setup:
    pixi install --locked

# Lint and check formatting of the ROS packages, with the same ruff version as `lint`.
ros-lint:
    pixi run --locked ruff check packages/provider-ros2
    pixi run --locked ruff format --check packages/provider-ros2

# Type-check the ROS packages against rclpy. The strictness is set in the package.
ros-types:
    pixi run --locked pyright -p packages/provider-ros2

# Run the ROS tests against the mock target. Extra arguments go to pytest.
ros-test *args:
    pixi run --locked pytest packages/provider-ros2 {{ args }}

# Everything the ROS lanes check: lint, types, and tests.
ros-check: ros-lint ros-types ros-test
