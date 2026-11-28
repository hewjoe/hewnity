# MyRobotLab Replacement: Research Pack (Session 1)

Date: 2026-10-17. Author: produced with Claude Code for Joe Hewitt. Purpose: understand the current state of MyRobotLab, MrlComm and InMoov2, survey the 2026 landscape (ROS 2 and everything else), and frame the options for a modern Python-first robot platform that starts with the InMoov and extends to Spot Micro. Session 2 pulls these documents into context and writes the specification.

This research pack now lives in `hewnity/research/`. It is a dated source archive, not an approved implementation specification. Start with the [2026-11-08 review](../docs/planning/01-review.md) and [project charter](../docs/planning/02-charter-and-principles.md) for the broader Hewnity scope and proposed next steps. The original research below retains its historical framing and recommendations; version, latency, interoperability, and licensing claims need verification when they affect a decision.

**Direction update, 2026-11-09:** [HEW-ADR-0001](../docs/decisions/0001-ros2-first-integration.md) records the owner's confirmed intent: first-class ROS 2 compatibility and heavy early reuse, MyRobotLab as another candidate integration, and incremental custom capabilities for improvements or experimentation. This supersedes the archive's custom-core/ROS-as-peripheral recommendation and blanket Java exclusion. Plugin versus programmatic mapping remains open; archived defaults do not resolve that choice.

## Historical next-session instructions

Use the current planning documents and accepted direction first. The original session instructions below are retained for provenance; the ROS 2 posture is now resolved as described above.

1. Read this README, then documents 07 and 08 first. They contain the synthesis, the recommended direction, the decisions to make, and the questions to answer.
2. Read 01 to 06 as reference. Each starts with a "Key takeaways" section written for the spec session, followed by the detailed agent report with file-and-line citations (01 to 03) or URL citations (04 to 06).
3. Answer the blocking questions in 08 (hardware per zone, appetite for hardware change, ROS 2 posture, bus choice, cloud versus local models) before drafting; the spec can proceed under the stated defaults otherwise.

Suggested opening prompt for session 2: "Read research/README.md, 07 and 08, then 01 to 06. Here are my answers to the open questions: ... Draft the architecture specification following the decisions table in 07, section 6."

## Documents

| File | What it covers | Words |
|---|---|---|
| [01-current-state-myrobotlab-core.md](01-current-state-myrobotlab-core.md) | Runtime and service model, messaging, config, Jython and Py4j, web UI and REST, hardware abstraction, kinematics, perception and AI services, logging, build, extension model, tests; project health from git; concepts to keep; ten hard-won lessons | ~5,000 |
| [02-current-state-mrlcomm-firmware-protocol.md](02-current-state-mrlcomm-firmware-protocol.md) | MrlComm v68 wire protocol and message catalogue, MCU device model, servo behaviour, boards and transports, the InMoov Nervo pin map, the Java emulator, known defects, what to keep and what to change | ~3,900 |
| [03-current-state-inmoov2.md](03-current-state-inmoov2.md) | InMoov2 peer tree and full servo table, config sets and lifecycle, zones and partial robots, calibration today, the gesture API and library, FSM and life scripts, ear-brain-mouth pipeline, LLM and VLM wiring, kinematics and 3D assets, hard-coded assumptions | ~4,700 |
| [04-landscape-ros2-assessment.md](04-landscape-ros2-assessment.md) | ROS 2 distros as of October 2026, Pi reality, Python packaging tax, micro-ROS on Teensy, ros2_control and MoveIt fit, Gazebo pairing, rosbridge and Foxglove, security and observability, LLM integrations, the hybrid bridge option | ~5,300 |
| [05-landscape-platforms-middleware-sim-webstack.md](05-landscape-platforms-middleware-sim-webstack.md) | Viam, Reachy Mini, LeRobot, dora-rs, copper-rs, Home Assistant as models; Zenoh, NATS, MQTT, iceoryx2 comparison; Klipper protocol, Telemetrix, bus servos, PCA9685, Nervo board, Teensy; MuJoCo, Gazebo, Genesis, viser, Rerun; FastAPI, auth, OpenTelemetry, config, plugins; comparison matrix and three architecture sketches | ~7,000 |
| [06-landscape-ai-voice-perception-kinematics-calibration.md](06-landscape-ai-voice-perception-kinematics-calibration.md) | MCP and agent frameworks for robots, Reachy Mini's tool surface, guardrails, VLA reality, local versus cloud latency, the voice stack, Kinect and alternatives, MediaPipe and YOLO, VLM on edge, IK libraries, safe calibration protocol, InMoov and Spot Micro community state, observability, recommended default stacks | ~6,800 |
| [07-requirements-options-and-recommended-direction.md](07-requirements-options-and-recommended-direction.md) | Requirements R1 to R20, traceability matrix (MRL, ROS 2, custom), candidate architectures A to E, eight creative alternatives, recommended layered architecture, sixteen decisions with recommendations, phasing, parity checklist, risks | ~3,900 |
| [08-open-questions-for-the-spec-session.md](08-open-questions-for-the-spec-session.md) | Forty-two questions grouped by hardware, platform, intelligence, calibration, operations, process and licensing, with defaults where reasonable and blocking ones marked | ~1,500 |

## Historical headline conclusions

- **MyRobotLab is in maintenance mode** (42 commits in 2025, 2 in 2026, three contributors). Its best ideas (self-describing services, peers, control/controller split, servo semantics, the ear-brain-mouth contract) are worth keeping as concepts; its threading, config, security and Python story are not.
- **MrlComm is firmware plus a serial protocol, not a bus.** Its schema-generated codec and emulator and its on-MCU velocity ramps should be copied; its lack of CRC, stop-and-wait acks, dead heartbeat and AVR-only reach should not. Klipper's host-MCU protocol is the model to copy for a Teensy or Mega successor.
- **ROS 2 wins on the model layer (URDF, tf2, Gazebo, MCAP) and loses on the platform layer** (config editing, web UI, auth, metrics, Python packaging). Recommended posture: a Python core that speaks the rosbridge protocol natively and reaches ROS 2 through maintained bridges when sim or MoveIt is wanted.
- **No off-the-shelf replacement exists.** Assemble: Reachy Mini's layering (daemon, FastAPI and WebSocket, Python SDK, MuJoCo behind the same joint API, Rust servo bus) plus Home Assistant's entity, state, action and config-entry model, on a Zenoh bus with TLS and auth, with MuJoCo and viser or urdf-loader for the twin.
- **Feedback bus servos are the real safe-calibration strategy**; for the existing PWM zones, per-rail current sensing plus incremental stepping with soft limits enforced in the joint layer is the "a little at a time" behaviour requested.
- **The agent surface should be a dozen curated tools with safety classes**, a supervisor outside the LLM, and sim pre-flight for motion. Cloud fast-tier models for conversation, local fallback, VLM off the Pi.
- **Start by bridging, not reflashing**: a Python MrlComm client generated from the existing schema drives the current Megas on day one, so platform work starts immediately and firmware or servo upgrades come later behind the same joint interface.

## Provenance

Documents 01 to 03 were produced by code-reading agents over the three local repos (myrobotlab at `c86c28975`, InMoov2 at `5715ec6b`, the stale mrlcomm repo) and their headline claims were spot-checked by hand. Documents 04 to 06 were produced by web-research agents that verified every version, date and license claim against primary sources on 2026-10-17 and flagged what they could not verify. Documents 07 and 08 and all "Key takeaways" sections are the session's synthesis.
