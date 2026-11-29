"""Write the published JSON Schemas, or check that they match the code.

    python -m hewnity_contracts.export [--check] DIRECTORY

The published files make every contract change a visible diff.
"""

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .capabilities import CAPABILITIES
from .metrics import CATALOG
from .operations import OperationEvent, operation_request_json_schema
from .profile import Profile
from .provider import ProviderInfo, ProviderStatus
from .values import Observation
from .version import CONTRACT_VERSION


def render() -> dict[str, str]:
    """Return every published file as `name -> text`."""
    documents: dict[str, Any] = {
        "operation-request.schema.json": operation_request_json_schema(),
        "operation-event.schema.json": OperationEvent.model_json_schema(),
        "observation.schema.json": Observation.model_json_schema(),
        "provider-info.schema.json": ProviderInfo.model_json_schema(),
        "provider-status.schema.json": ProviderStatus.model_json_schema(),
        "profile.schema.json": Profile.model_json_schema(by_alias=True),
        "capabilities.json": {
            "contract_version": CONTRACT_VERSION,
            "capabilities": {
                name: {
                    "summary": spec.summary,
                    "default_safety_class": spec.default_safety_class.value,
                    "args": spec.args_json_schema(),
                }
                for name, spec in CAPABILITIES.items()
            },
        },
        "metric-catalog.json": {
            "contract_version": CONTRACT_VERSION,
            "metrics": [metric.model_dump(mode="json") for metric in CATALOG],
        },
    }
    return {
        name: json.dumps(document, indent=2, sort_keys=True) + "\n"
        for name, document in documents.items()
    }


def differences(directory: Path) -> list[str]:
    """Return one message per published file that is missing, stale, or unexpected."""
    expected = render()
    problems: list[str] = []
    for name, text in expected.items():
        path = directory / name
        if not path.exists():
            problems.append(f"missing: {name}")
        elif path.read_text(encoding="utf-8") != text:
            problems.append(f"out of date: {name}")
    if directory.exists():
        for path in sorted(directory.glob("*.json")):
            if path.name not in expected:
                problems.append(f"unexpected: {path.name}")
    return problems


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--check", action="store_true", help="compare; write nothing")
    arguments = parser.parse_args(argv)
    directory: Path = arguments.directory

    if arguments.check:
        problems = differences(directory)
        for problem in problems:
            sys.stderr.write(problem + "\n")
        if problems:
            sys.stderr.write("published schemas differ from the code; run `just schemas`\n")
            return 1
        sys.stdout.write("published schemas match the code\n")
        return 0

    directory.mkdir(parents=True, exist_ok=True)
    for name, text in render().items():
        (directory / name).write_text(text, encoding="utf-8")
    sys.stdout.write(f"wrote {len(render())} files to {directory}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
