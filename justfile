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
