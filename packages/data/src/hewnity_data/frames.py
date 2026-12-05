"""Frames: one episode's joint positions at a fixed rate, commanded and observed side by side.

Frame `i` is at `t_start + i / rate_hz`, from the episode's first event through its last.

Observed. Each joint shows the latest `joint.position.observed` value reported at or before
the frame time, with the kind it was reported with and its age. Nothing is interpolated and
nothing is taken from after the frame time, so a frame never shows a value that no provider
reported. Before a joint's first report the value is unknown.

Commanded. A provider reports no commanded positions yet, so the only command a recording
holds is the target in a `joint.move` request. A joint shows that target, with kind
`commanded`, from the operation's first `running` event through the event that ends the
running state. Outside that window, and for joints the request does not name, the commanded
value is unknown.
"""

import math
from bisect import bisect_right
from collections.abc import Iterable, Sequence

from hewnity_contracts import (
    JointMoveRequest,
    Observation,
    OperationEvent,
    OperationRequest,
    OperationState,
    Unit,
    ValueKind,
)

from .episodes import span
from .layout import to_ns
from .models import Frame, FrameTable, Sample

_POSITION = "joint.position.observed"
_UNIT = Unit.RADIAN
_NS = 1_000_000_000


def _commanded_window(history: Sequence[OperationEvent]) -> tuple[int, int | None] | None:
    """The time from the first `running` event through the event that ends running."""
    start: int | None = None
    for event in history:
        if event.state is OperationState.RUNNING:
            if start is None:
                start = to_ns(event.at)
        elif start is not None:
            return start, to_ns(event.at)
    return None if start is None else (start, None)


def _positions(samples: Iterable[Sample]) -> dict[str, tuple[list[int], list[Observation]]]:
    """Each joint's position reports in time order. Reports at one instant keep written order."""
    reports: dict[str, list[tuple[int, Observation]]] = {}
    for sample in samples:
        observation = sample.observation
        if sample.metric == _POSITION and sample.joint is not None and observation.unit is _UNIT:
            reports.setdefault(sample.joint, []).append(
                (to_ns(observation.observed_at), observation)
            )
    series: dict[str, tuple[list[int], list[Observation]]] = {}
    for joint, joint_reports in reports.items():
        joint_reports.sort(key=lambda report: report[0])
        series[joint] = ([time for time, _ in joint_reports], [o for _, o in joint_reports])
    return series


def build_frames(
    request: OperationRequest,
    history: Sequence[OperationEvent],
    samples: Iterable[Sample],
    *,
    rate_hz: float,
) -> FrameTable:
    """Build the frame table for one operation from its request, its events, and the samples."""
    if not (math.isfinite(rate_hz) and rate_hz > 0):
        raise ValueError("rate_hz must be a positive number")

    start, end = span(request, history)
    start_ns, end_ns = to_ns(start), to_ns(end)
    targets = dict(request.args.targets) if isinstance(request, JointMoveRequest) else {}
    window = _commanded_window(history)
    series = _positions(samples)
    joints = tuple(sorted(set(series) | set(targets)))

    frames: list[Frame] = []
    while (time := start_ns + round(len(frames) * _NS / rate_hz)) <= end_ns:
        commanded: list[float | None] = []
        observed: list[Observation | None] = []
        ages: list[float | None] = []
        in_window = (
            window is not None and window[0] <= time and (window[1] is None or time <= window[1])
        )
        for joint in joints:
            commanded.append(targets.get(joint) if in_window else None)
            times, observations = series.get(joint, ([], []))
            latest = bisect_right(times, time) - 1
            observed.append(observations[latest] if latest >= 0 else None)
            ages.append((time - times[latest]) / _NS if latest >= 0 else None)
        frames.append(
            Frame(
                index=len(frames),
                t_s=len(frames) / rate_hz,
                commanded=tuple(commanded),
                commanded_kind=tuple(
                    ValueKind.UNKNOWN if value is None else ValueKind.COMMANDED
                    for value in commanded
                ),
                observed=tuple(None if o is None else o.value for o in observed),
                observed_kind=tuple(ValueKind.UNKNOWN if o is None else o.kind for o in observed),
                observed_age_s=tuple(ages),
            )
        )
    return FrameTable(
        episode_id=request.operation_id,
        rate_hz=rate_hz,
        unit=_UNIT,
        joints=joints,
        frames=tuple(frames),
    )
