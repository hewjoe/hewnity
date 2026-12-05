# HEW-ADR-0008: Data, recording, and observability

Date: 2026-11-28. Status: accepted by the owner on 2026-11-28. It replaces the working recommendation for HEW-D9. Validation: the metric catalog exists in the contracts package, and a recorder exists for the fake target. Nothing here has run with ROS 2, and nothing is measured. See the verification notes at the end.

## Context

The owner wants all collectable metrics captured in a form that supports analysis and training ([HEW-ADR-0002](0002-development-model-and-priorities.md)). HEW-D9 proposed the opposite order: logs first, recording later. The pairing of what was commanded with what was observed cannot be added to old recordings afterwards, so it has to be designed in.

Two risks pull the other way. The review's privacy findings apply to recordings as much as to memory (HEW-RK12). And the robot's computer has limited CPU and disk.

## Decision

1. **Record action and observation together**, at a fixed rate set per profile. Every value carries its kind: measured, commanded, estimated, or simulated.
2. **An operation is an episode.** Its record holds the ID, task text, principal, outcome, evidence, and the profile, calibration, and provider revisions.
3. **MCAP is the recording container**, written by rosbag2. The supervisor also keeps operation records in a durable local store, and writes them into the recording so that a recording explains itself.
4. **Three tiers.**

   | Tier | Contents | Default | Retention |
   |---|---|---|---|
   | Operations | Operation and event records | Always on, durable | Kept until deleted |
   | Telemetry | Joint commands and states, currents, temperatures, rail voltage, loop timing, host CPU and memory | Always on, in a ring buffer | Promoted to durable on a fault or on request |
   | Media | Camera, depth, audio | Off | Only when the profile allows it, with its own retention |

5. **A metric catalog lives in the contracts package.** Each entry has a name, unit, source, rate, tier, and privacy class. CI fails when code emits a metric the catalog does not list.
6. **Software telemetry uses OpenTelemetry**: traces, metrics, and structured JSON logs. The trace ID is stored on the operation. The platform runs with no collector and exports when one is configured. High-rate signals go to the recording, not to OpenTelemetry.
7. **Export and viewing.** Episodes export to [LeRobotDataset v3](https://huggingface.co/docs/lerobot/lerobot-dataset-v3) for training. Rerun and Foxglove are viewers, not runtime dependencies.
8. **Privacy rules cover every copy.** Recordings, logs, test fixtures, and exports follow the same rules, and deletion reaches exports.
9. **The recorder has a budget.** Each profile sets CPU and disk limits. Over budget, the recorder drops the lowest tier first and records that it did. It never drops operation records silently.

## Limits to state plainly

- A servo with no feedback has no measured position. Its state is an estimate, flagged as such, and is not valid training data for a closed-loop policy ([research 06](../../research/06-landscape-ai-voice-perception-kinematics-calibration.md)).
- Training is realistic first for the rover and RC car, for Spot Micro in simulation, and for any joint with feedback. InMoov recordings serve analysis.

## Alternatives

| Alternative | Why not |
|---|---|
| Logs first, recording when a question demands it (the earlier HEW-D9) | Paired action and observation cannot be reconstructed later |
| Rerun's own format as the canonical store | MCAP is what rosbag2 writes and what most robotics tools read; Rerun opens MCAP directly |
| Parquet only | Good for analysis, poor for live multi-rate streams and video |
| Recording everything, including media, always | Breaks the privacy priority and the resource budget |

## Consequences

- The data lane can start against the fake provider, with a golden recording as its test fixture.
- Every provider must emit commanded and observed values in the catalog's terms, which is part of the conformance scenarios.
- Recording costs CPU and disk on the robot. The budget in item 9 is measured on the target computer before it is trusted.

## To verify

1. rosbag2 writes MCAP in the chosen environment on macOS.
2. Whether to use an existing rosbag-to-LeRobot converter or write a small exporter. Several converters exist, including [rosetta](https://discourse.openrobotics.org/t/announcing-rosetta-a-ros-2-lerobot-bridge/50657); none is official.
3. The recorder's overhead on the robot's computer.

## Revisit

Revisit the tiers when the first household recording is proposed, and the container if a needed tool cannot read MCAP.

## Verification notes

Added after acceptance. These record what was checked and when; they do not change the decision.

- **2026-12-05, a recorder exists for the path with no ROS.** From the data lane (pull request #6). It writes the contract types to MCAP with the `mcap` Python library and reads them back as episodes and fixed-rate frames. It has been fed by the fake provider only. Decision item 3 names rosbag2 as the writer; that still applies to the ROS targets and has not been tried.
- **2026-12-05, what the contracts do not yet support.** Observation names are not connected to the metric catalog, so decision item 5 cannot be enforced from the contracts alone. No provider reports commanded values, so decision item 1 is met only by using the request's target. The profile has no frame rate. The ring buffer, the budget, OpenTelemetry, and the LeRobot export are not built.
