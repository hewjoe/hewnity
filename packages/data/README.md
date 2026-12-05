# hewnity-data

The first slice of the data plane: a recorder that writes operation requests, operation events, and observations to one self-describing MCAP file, and a reader that turns the file back into those values, into one episode per operation, and into fixed-rate frames with the commanded and the observed position of each joint side by side. It is a library. It has no ROS, no clock, and no wiring into a supervisor. Decision behind it: [HEW-ADR-0008](../../docs/decisions/0008-data-recording-and-observability.md); the episode record follows sketch 4 of the [interface sketches](../../docs/planning/05-interface-sketches.md).

Status: version 0.1.0, written 2026-11-29, for contracts 0.1.0. Only the fake provider in `hewnity-testkit` has fed it.

## What a pass means

The tests pass against the fake provider, and against values built by hand. That establishes the layout of a recording, the round trip, the refusal rules, and the frame arithmetic. It says nothing about ROS 2, rosbag2, a real robot, or the recorder's cost on the robot's computer. Every value the fake reports is `simulated`; the `measured` values in the tests are built by hand.

## Using it

```python
from hewnity_data import Recorder, read_recording

with Recorder("run.mcap", provider.info) as recorder:  # media is off unless allow_media=True
    recorder.write_request(request)
    recorder.write_event(event)
    recorder.write_observation(observation)

recording = read_recording("run.mcap")
recording.damage  # empty for an intact file
for episode in recording.episodes():  # one per operation
    table = recording.frames(episode.episode_id, rate_hz=30.0)
```

## Layout of a recording

| Part | Content |
|---|---|
| Metadata `hewnity.recording`, written first | `format`, `robot_id`, `target`, `contract_version`, `provider_id`, `provider_version`, `recorder_version`, `media_allowed` |
| Channel `/hewnity/operations/request` | `OperationRequest` as JSON, logged at `issued_at` |
| Channel `/hewnity/operations/event` | `OperationEvent` as JSON, logged at `at` |
| Channel `/hewnity/<tier>/<metric>/<joint>` | `Observation` as JSON, logged at `observed_at`. Channel metadata: `metric`, `unit`, `tier`, `privacy`, `joint` |
| Schemas | The JSON Schema of each contract type, as published in `packages/contracts/schemas/` |
| Metadata `hewnity.recorder.refusals`, written on close | `<reason>:<name>` to a count |

## Choices made here

Each is a default the owner can overturn in review.

| Question | Choice | Why |
|---|---|---|
| Observation names and catalog names do not line up | `<assembly>.<joint>.<quantity>` maps to the joint metric for `position`, `velocity`, `current`, or `temperature`. A name that is itself a catalog metric with no label beyond the robot maps to itself. Anything else is refused as uncatalogued | It records what the fake emits without changing a contract. The observation is written unchanged; the catalog name goes on the channel, so the reader never parses names |
| The golden recording, with `*.mcap` ignored | Regenerated in memory on every test run from a script in `tests/support.py`, and compared with the committed `tests/golden.summary.jsonl` | No recording enters the repo and no exception to the ignore rule is needed. A change shows up as a text diff. The cost: no test reads a file written by an older version |
| Where an episode starts | At the operation's first event, on the provider's clock. `duration_s` runs to the terminal event | `issued_at` is the issuer's clock and can be long before acceptance. The catalog defines `operation.duration` the same way |
| Observed side of a frame | The latest report at or before the frame time, with its kind and its age. No interpolation, no look-ahead | An interpolated value is an estimate that no provider reported, and it would carry a kind it did not earn |
| Commanded side of a frame | The request's target, from the first `running` event through the event that ends running. Unknown otherwise, and for joints the request does not name | A provider reports no commanded positions yet. A target that was refused, queued, or cancelled was not being sent |
| How refusals are counted | By reason and observation name, on the recorder and in the file. Nothing is refused by raising | A caller should not need a try block to stay within the rules, and a recording should say what it left out |
| Media and personal data | A metric in the media tier, or classed `personal`, is refused unless `allow_media` is set | Ground rule 8 covers personal data of any tier, and the profile has one switch |
| Value kinds on a virtual target | Nothing labelled `measured` is written or read back. An event keeps its place with the offending observation removed; an event whose evidence claims a measurement is refused whole | Ground rule 4. The episode then reports an unknown outcome, which is what the evidence supports |
| What reaches the file when | A request and each change of an operation's state are flushed as written. Progress updates and telemetry are buffered | A file that is never closed still shows which operations were under way |
| A damaged file | Never an exception. `damage` says what happened and everything before the damage is returned | An operator needs the readable part of a recording most when something went wrong |

## Sketch 4 fields an episode cannot fill yet

| Field | What would supply it |
|---|---|
| `profile` | The profile name and revision, from the profiles lane, in a contract the recorder is given |
| `granted_by` | A grant on the operation envelope, from the supervisor's permission model |
| `revisions.calibration` | A calibration contract with a revision |
| `revisions.hewnity` | A platform version. The episode names the contracts and recorder versions instead |
| `fps` | The frame rate in the profile's recorder settings. It is a parameter of `frames()` today |

## Not in this slice

rosbag2, export to LeRobotDataset, the telemetry ring buffer and promotion to durable storage, the CPU and disk budget, OpenTelemetry, media, and any database. The reader loads a whole file into memory and stops at the first unreadable record.
