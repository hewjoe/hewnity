"""Fixtures for the data plane's tests: the golden run, recorded once for the session."""

import pytest
from hewnity_data import Recording

from .support import GoldenRun, read, record_golden


@pytest.fixture(scope="session")
def golden_run() -> GoldenRun:
    """The golden recording's bytes, and what was written into it."""
    return record_golden()


@pytest.fixture(scope="session")
def golden(golden_run: GoldenRun) -> Recording:
    """The golden recording as the reader returns it."""
    return read(golden_run.data)
