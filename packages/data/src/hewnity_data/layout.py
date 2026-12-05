"""The layout of a Hewnity recording: the names the recorder writes and the reader looks for.

A recording is one MCAP file (HEW-ADR-0008):

- A metadata record named `hewnity.recording`, written first, says which robot, target,
  provider, and contract version the file holds.
- Operation requests and operation events have one channel each, in the operations tier.
- Observations have one channel per catalog metric and joint. The channel's metadata
  names the catalog metric, so the reader never parses an observation name.
- Every channel carries the JSON Schema of its contract type, and every message is the
  contract value as JSON. Its log time is the value's own timestamp.
- A metadata record named `hewnity.recorder.refusals`, written on close, counts what the
  recorder refused.
"""

from datetime import UTC, datetime, timedelta
from importlib.metadata import version
from typing import Final

from hewnity_contracts import Tier

FORMAT: Final = "hewnity.recording/v0"
RECORDER_VERSION: Final = version("hewnity-data")

RECORDING_METADATA: Final = "hewnity.recording"
REFUSALS_METADATA: Final = "hewnity.recorder.refusals"

REQUEST_TOPIC: Final = "/hewnity/operations/request"
EVENT_TOPIC: Final = "/hewnity/operations/event"

REQUEST_SCHEMA: Final = "hewnity.OperationRequest"
EVENT_SCHEMA: Final = "hewnity.OperationEvent"
OBSERVATION_SCHEMA: Final = "hewnity.Observation"

# Keys of an observation channel's metadata.
METRIC_KEY: Final = "metric"
JOINT_KEY: Final = "joint"

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_MICROSECOND = timedelta(microseconds=1)


def observation_topic(tier: Tier, metric: str, joint: str | None) -> str:
    """Name the channel for one catalog metric, and for one joint when the metric has one."""
    topic = f"/hewnity/{tier.value}/{metric}"
    return topic if joint is None else f"{topic}/{joint}"


def to_ns(moment: datetime) -> int:
    """Nanoseconds since the Unix epoch, exact to the microsecond a datetime carries."""
    return ((moment - _EPOCH) // _MICROSECOND) * 1000
