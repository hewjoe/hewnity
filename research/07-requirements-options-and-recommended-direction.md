# 07. Requirements, Options and Recommended Direction

> Direction update, 2026-11-09: [HEW-ADR-0001](../docs/decisions/0001-ros2-first-integration.md) supersedes the custom-core/ROS-as-peripheral recommendation below. Hewnity will lean heavily on ROS 2 as a first-class integration, consider MyRobotLab as another provider, and permit incremental custom implementations and experiments. R1's blanket exclusion of Java no longer applies to an optional MyRobotLab integration. The requirements and choices below retain their historical wording; use the current planning documents for implementation direction.

Research session 1 of the MyRobotLab replacement project. Date: 2026-10-17.
This is the synthesis document. It restates the requirements, traces each one against MyRobotLab today, ROS 2 all-in, and a custom Python platform, lays out the candidate architectures, and ends with a recommended direction and the decisions the specification session has to make. Evidence for every claim is in documents 01 to 06.

## 1. Requirements restated

| ID | Requirement (from the brief) |
|---|---|
| R1 | Python-first development; no Java runtime or build in the loop |
| R2 | A bus/middleware chosen for security, performance and usability; Rust is acceptable for the core |
| R3 | At least as capable as MyRobotLab plus InMoov2 for the InMoov |
| R4 | Modern, stable robot management platform: InMoov first, Spot Micro next, other robots later |
| R5 | ROS 2 evaluated honestly against a custom build |
| R6 | Safe incremental calibration that cannot overshoot and snap parts |
| R7 | Forward and inverse kinematics to estimate where extremities are in 3D |
| R8 | Brain runs on any Python host including Raspberry Pi; microcontrollers such as Teensy for low-level I/O |
| R9 | Fully AI-enabled: tool calls that let conversational interfaces drive the robot in plain terms |
| R10 | Sensors: a camera in each eye, Xbox Kinect in the chest, ultrasonic sensors, microphone |
| R11 | Four independently powered zones (left arm, right arm, torso, head); arms usable standalone |
| R12 | Robot settings in version-controlled config that evolves with the robot |
| R13 | Calibration that is easy and intuitive |
| R14 | A 3D simulation engine so tests run when the robot is disconnected |
| R15 | Modern, flexible web UI for configuration and action |
| R16 | REST and CLI interfaces for extension |
| R17 | Built-in capabilities plus a very easy extension path |
| R18 | Basic user authentication at minimum, OAuth for advanced use |
| R19 | Logs and metrics forwarded to a collector, with different operational views |
| R20 | Chatbots as embodied agents that answer from local sensors and state or external tools |

A note on R8: Teensy 4.x cannot host the brain. MicroPython has an official Teensy 4.1 build and CircuitPython builds for it with caveats, but neither runs the CPython stack (numpy, OpenCV, Zenoh, FastAPI). The workable split is "brain on any CPython host; Teensy, ESP32, RP2040 or the existing Megas as I/O nodes". This document assumes that split.

## 2. Traceability matrix

Legend: ● satisfied out of the box, ◐ partial or needs custom work, ○ absent.

| Req | MyRobotLab today (docs 01-03) | ROS 2 all-in (doc 04) | Custom Python platform (docs 05-06) |
|---|---|---|---|
| R1 Python-first | ○ Jython 2.7 or Py4j bridge | ◐ rclpy works; colcon/ament, `ament_cmake` for messages, venv friction | ● |
| R2 Secure, fast bus | ○ hand-rolled queues, no auth | ◐ DDS or Zenoh; SROS2 off by default; nothing for browsers | ● Zenoh with TLS, auth, ACL; or NATS |
| R3 Parity with MRL | ● by definition | ◐ drivers exist; InMoov behaviour layer must be rewritten | ◐ must be rebuilt; gesture library portable via shim |
| R4 Multi-robot platform | ◐ InMoov-centric | ● workspace per robot | ● if the robot model is URDF plus zones from day one |
| R6 Safe calibration | ○ sliders, no feedback, snaps on enable | ○ params are storage, not workflow | ◐ build it; feedback servos make it real |
| R7 FK/IK | ◐ DH prototype, "orientation not supported" | ● URDF + robot_state_publisher + tf2; MoveIt heavy | ● Pinocchio/ikpy/mink over the same URDF |
| R8 Pi brain, MCU I/O | ◐ Java on Pi; AVR only | ◐ Ubuntu arm64 Tier 1; micro-ROS Teensy with static pools | ● aarch64 wheels for everything chosen; Klipper-style MCU protocol |
| R9 LLM tool calls | ◐ LLM/VLM services, AIML oob tags | ◐ ros-mcp-server, RAI, ROSA | ● tool registry is the primary surface; MCP native |
| R10 Sensors | ● OpenCV, OpenNI (Kinect v1), ultrasonic, Chrome ear | ◐ community Kinect v1 driver, cv_bridge, whisper_ros | ◐ libfreenect, OpenCV, local STT; all Python |
| R11 Zones | ◐ partial robots work; no zone or power concept | ◐ namespaces per zone; no power model | ● zones are first-class, discoverable, offline-aware |
| R12 Versioned config | ◐ generated YAML with nulls and class tags, not separable | ◐ URDF, params, launch in git; no schema or migrations | ● Pydantic-schema'd layered YAML with migrations |
| R13 Intuitive calibration | ○ | ○ | ◐ wizard to build |
| R14 Simulation | ◐ JMonkeyEngine mirror, no physics | ● Gazebo per LTS, MuJoCo via ros2_control | ● MuJoCo behind the joint API; Gazebo via bridge if wanted |
| R15 Web UI | ◐ AngularJS 1.5, no build | ◐ rosbridge + roslibjs; no product UI | ◐ build it on FastAPI + React or NiceGUI |
| R16 REST + CLI | ● path grammar mirrors messages; in-process CLI | ◐ ros2 CLI excellent; no REST | ● FastAPI OpenAPI + Typer from one schema |
| R17 Extensions | ○ compile into monorepo | ● packages, but colcon | ● pluggy + entry points, pip-installable |
| R18 Auth | ○ dead `isAuthorized`, `user=root` | ○ none for web; SROS2 for DDS | ● local users + API tokens + OIDC |
| R19 Observability | ○ Logback file, no metrics | ◐ rosout, ros2_tracing, MCAP; no exporter | ● OpenTelemetry + Prometheus + MCAP |
| R20 Embodied agent | ◐ ProgramAB + LLM glue; no state model | ◐ RAI | ● state store + tools + voice pipeline |

Reading across: ROS 2 wins on R7 and R14 and ties on R16; a custom platform wins on everything that makes this a "management platform" (R1, R2, R11, R12, R15, R17, R18, R19, R20). The strongest design borrows ROS 2's model layer (URDF, MCAP, the rosbridge protocol) without adopting its build system.

## 3. Candidate architectures

### A. Keep MyRobotLab and modernize it
Rejected. It fails R1 outright, upstream is in maintenance mode with a two-to-three person bus factor (document 01), security is absent by construction, and the threading and config layers would need rewriting anyway.

### B. ROS 2 all-in
Jazzy on Ubuntu Server 24.04 on the Pi, rclpy nodes, micro-ROS on Teensy, URDF plus robot_state_publisher, MoveIt or Pinocchio, Gazebo Harmonic on the laptop, rosbridge plus roslibjs UI, `ros-mcp-server` for LLM control, and a hand-built FastAPI gateway for auth, REST, metrics and config editing.

Pros: the model layer is free (R7, R14), MCAP recording and Foxglove are free, an InMoov URDF with ros2_control and gz-sim exists, a Spot Micro Jazzy stack exists, and the ecosystem will outlive any hobby project.

Cons: colcon and ament for pure-Python code, `ament_cmake` for any custom message, OS and Python version pinned per LTS on every host, Raspberry Pi OS unsupported, a five-month-old LTS the ecosystem has not caught up with, Python nodes as separate processes on a Pi, ros2_control hardware interfaces in C++, and none of the platform features (R12 editing, R15, R18, R19) exist. Document 04's verdict: this trades Java's weight for colcon's.

### C. Custom Python platform with an optional ROS 2 bridge (recommended)
A Reachy-Mini-style daemon on the Pi: entity registry, typed state store, Pydantic config, calibration and motion services, kinematics over URDF, MuJoCo behind the same joint interface, Zenoh bus with TLS and auth, FastAPI REST and WebSocket edge with OpenAPI, Typer CLI, MCP server, optional rosbridge-protocol endpoint, OpenTelemetry and MCAP, pluggy extensions, React or NiceGUI front end.

Pros: satisfies every platform requirement natively, one language and one packaging story (uv, pyproject), every chosen library has aarch64 wheels, direct control over security and observability, and the rosbridge protocol endpoint means Foxglove, roslibjs, Vizanti and `ros-mcp-server` work without ROS 2 at the core.

Cons: you build the platform; Python servo loops jitter above about 100 Hz (mitigated by time-stamped setpoints executed on the MCU or by bus servos); camera fan-out costs CPU (mitigated by GStreamer and WebRTC as Reachy Mini does).

### D. Rust core plus Python extensions
dora-rs 1.x (Python nodes, Arrow shared memory, Zenoh and ROS 2 bridging) or copper-rs 1.3 (deterministic, log and replay, bare-metal reach, no Python bindings) as the spine, Python above it over Zenoh or gRPC.

Assessment: not needed on day one for 50 position-controlled hobby servos at 50 to 100 Hz. Design the seams (Zenoh key space, a `JointBackend` interface, time-stamped setpoints) so a Rust spine can replace the Python motion loop later without touching behaviours, UI or tools. dora-rs went GA on 2026-09-02; give it a few releases.

### E. Adopt Viam
Rejected. The server is AGPL-3.0 and the config and fleet experience is cloud-first with a 60-day offline grace. It fails R12 as a git-native workflow. Its component and module API is worth reading.

## 4. Creative alternatives worth carrying into the spec

These challenge the traditional "service framework plus firmware" shape that MyRobotLab and most hobby stacks share.

1. **Tool-first platform ("every capability is a tool").** MyRobotLab's best idea was "every method is a topic". The 2026 equivalent is a single typed tool registry (name, description, JSON schema, permission, safety class) from which REST routes, CLI commands, MCP tools, the web UI's action panel and the agent's tool list are all generated. One definition, five surfaces, one authorization check. It also makes R9 and R20 the default rather than a bolt-on.

2. **Zones as self-describing nodes on the bus.** Each zone (arm, torso, head) is its own node that advertises its joints, sensors, calibration and health on Zenoh when powered. A zone that is off is simply absent; behaviours and gestures query capabilities instead of hard-coding `isStarted` checks. A standalone arm works with a Pi Zero, an ESP32 running zenoh-pico, or a Teensy over USB to any host. This is the direct realisation of R11 and is something neither MyRobotLab nor ROS 2 gives you.

3. **Bridge first, replace later.** MrlComm v68 is a simple protocol with a single schema file. A Python codec generated from `arduinoMsgs.schema` can drive the existing Megas and Nervo boards on day one without reflashing. That lets the platform, config, UI and calibration work start immediately; a Klipper-style firmware for Teensy or Mega, and bus servos for upgraded joints, come later behind the same `JointBackend` interface.

4. **Feedback servos as the calibration strategy, not just a hardware upgrade.** Feetech STS3215-class bus servos report position, load, current and temperature. Calibration becomes: torque off, move the limb by hand to each end stop, read positions, set soft limits, approach each limit under torque at low speed while watching load, back off on a load spike. For PWM servos without feedback, the same wizard uses incremental stepping with per-rail current sensing (INA219 or ACS712) and a conservative default range, which is the "a little at a time" behaviour requested in R6.

5. **Gestures as data with a Python shim.** Store gestures as keyframe timelines (YAML or JSON: joint, target, duration, easing, optional speech and expression tracks) so the UI can edit, blend, interrupt and preview them in the simulator. Keep a thin Python module that implements `moveHead`, `moveArm`, `moveHand`, `moveTorso`, `setXSpeed`, `rest`, `finishedGesture` and `speak` so the 223 existing Jython gestures run after a mechanical Python 3 conversion.

6. **A queryable world model instead of predicates.** One typed state store (joint positions, zone health, rail voltages, last detections, people present, time, location) with history recorded to MCAP. The agent answers "how are you" from it through tools, the UI renders from it, and the simulator writes to the same store. Home Assistant's entity and state machine is the model to copy.

7. **Sim-first validation of agent actions.** Because MuJoCo sits behind the same joint API, any LLM-proposed motion can be pre-flighted in the twin (limits, self-collision against the URDF, reachability) before it is sent to hardware. This is the safety rail that makes R9 acceptable on a real robot.

8. **URDF as the single robot model.** Adopting URDF regardless of ROS 2 unlocks Pinocchio, ikpy, mink, MuJoCo, viser, urdf-loader, Rerun, Foxglove and the ROS 2 bridge. The existing InMoov xacro (Lucy-Robotics) and Spot Micro xacro (mike4192) are the starting points, re-measured against your builds.

## 5. Recommended direction

Build architecture C with the seams for D, treat ROS 2 as an optional peripheral, and start with alternative 3 so the existing hardware works on day one.

```
+-----------------------------------------------------------------------------------+
| Surfaces      Web UI (React+urdf-loader | NiceGUI+viser)   CLI (Typer)   MCP server |
|               REST + WebSocket (FastAPI, OpenAPI)   rosbridge-protocol endpoint     |
|               Auth: local users + API tokens + OIDC (Authlib)                       |
+-----------------------------------------------------------------------------------+
| Intelligence  Agent runtime (tools from registry)  Voice pipeline  VLM/perception   |
|               World model / state store (typed, history -> MCAP)                    |
+-----------------------------------------------------------------------------------+
| Core daemon   Tool registry   Entity registry   Config (Pydantic, layered YAML)     |
|  "robotd"     Calibration service   Motion service (timelines, blending, limits)    |
|               Kinematics (URDF: Pinocchio / ikpy / mink)   Safety (watchdog, estop) |
|               Sim backend (MuJoCo) behind the same JointBackend as hardware         |
|               Observability (OpenTelemetry, structlog, Prometheus, MCAP recorder)   |
|               Plugins (pluggy hook specs + entry points)                            |
+-----------------------------------------------------------------------------------+
| Bus           Zenoh (TLS + auth + ACL), key-space per robot/zone/entity             |
+-----------------------------------------------------------------------------------+
| Zone nodes    head | left arm | right arm | torso   (each self-describing, optional) |
|  backends     MrlComm bridge (day 1) | Klipper-style Teensy/Mega firmware |         |
|               Feetech/Dynamixel bus | PCA9685 | MuJoCo (sim)                          |
| Sensors       eye cameras (GStreamer/WebRTC) | Kinect v1 (libfreenect) |             |
|               ultrasonics (MCU) | microphone (local STT) | current sensing per rail  |
+-----------------------------------------------------------------------------------+
| Optional      ROS 2 adapter on the laptop: /joint_states, tf2, RViz, Gazebo, MoveIt |
|               zenoh-bridge-ros2dds for remote graphs; Foxglove via MCAP or rosbridge|
+-----------------------------------------------------------------------------------+
```

Design principles, each traceable to a lesson in documents 01 to 03:

- Declared, typed topics and tools; no naming-convention dispatch and no overloads at the JSON boundary.
- One send semantics: async by default, explicit await, UUID correlation ids, explicit per-topic backpressure policy.
- Config is intent, loaded purely, schema-validated, layered (topology, zone, calibration per robot instance, behaviour, secrets via SOPS) and migrated by version.
- Hardware links are sessions: capability handshake, heartbeat with MCU fail-safe, resync on reconnect, feedback-driven completion, time-stamped setpoints for multi-board synchronisation.
- Security and observability are present in the first commit: TLS and auth on the bus, authenticated edge, structured logs with correlation ids, metrics for loop latency, dropped messages, servo load and rail voltage.
- Shutdown is ordered, asynchronous and timeout-bounded; nothing joins its own thread.
- Every backend has a virtual implementation; the simulator is a backend, not a viewer.

### 5.1 The intelligence layer in one page (details in document 06)

- **Tools, not topics.** The agent sees a curated set of primitives: `look_at`, `move_head`, `gesture(name)`, `say`, `grasp(hand, kind)`, `describe_scene`, `get_state(query)`, `remember`, `walk(vx, vy, yaw)` for Spot Micro. Each tool declares a safety class: free (speak, small head motion), pre-flight (any arm or torso motion runs through the MuJoCo twin for limits and self-collision first), confirm (large-amplitude or near-person motion returns `needs_confirmation`), never (calibration, zone power, limit edits).
- **Supervisor outside the LLM.** Soft limits, velocity caps, rate limits, current and temperature watchdogs and the e-stop live in the joint layer and zone nodes. The model cannot bypass them because it never addresses joints directly.
- **Two deployment modes behind one protocol.** Cloud mode: local wake word, VAD and echo cancellation on the robot, then a fast cloud model with tool use, about 1 to 1.5 s per turn, or a full-duplex speech API at 0.6 to 1 s. Local mode: the same front end, a 3B to 4B model on the Pi, 2.5 to 5 s per turn, mitigated by scripted fast paths (greetings, "look at me") that bypass the model and by head and eye motion that starts on end-of-speech rather than on reply. Building the client against the OpenAI Realtime protocol lets a LAN GPU box replace the cloud later without code changes.
- **World model as the source of answers.** "How are you", "what do you see", "is your left arm on" are answered by tools over the typed state store (zone health, rail voltages, last detections, people present, time), not by canned text. VLM descriptions and perception results are written into the same store.
- **Perception on the right box.** MediaPipe face and pose on the Pi from the eye cameras; OAK-D-Lite for depth and on-camera detection; YOLO26 (AGPL) or Hailo pose if a HAT is added; VLM and Kinect processing on a LAN GPU box or the cloud, never on the Pi CPU.

## 6. Decisions for the specification session

| # | Decision | Recommendation | Alternatives and why not |
|---|---|---|---|
| D1 | Internal bus | Zenoh (Rust core, aarch64 wheels, TLS, auth, ACL, zenoh-pico for ESP32/Pico, ROS 2 bridges) | NATS if a classic broker with JWT auth is preferred (loses MCU reach and ROS bridge); MQTT only for house-network telemetry |
| D2 | MCU strategy | Phase it: Python MrlComm bridge for existing Megas; Klipper-style firmware for Teensy 4.1 or Mega on the Nervo footprint; bus servos for upgraded joints; all behind `JointBackend` | micro-ROS only if B is chosen; Telemetrix is AGPL and has no Teensy build |
| D3 | Language split | Python core now; Rust spine later behind the same seams | Rust-first (copper has no Python bindings; dora 1.x is one month GA) |
| D4 | ROS 2 posture | Not the core; rosbridge-protocol endpoint native; one rclpy adapter on the laptop for sim and MoveIt; URDF as the robot model regardless | All-in (document 04 verdict) |
| D5 | Simulator | MuJoCo behind the joint API; viser or urdf-loader for the browser twin; Rerun for timelines | Gazebo only via the ROS adapter; Genesis and Isaac out of scope |
| D6 | Config format | Pydantic v2 schemas, layered YAML, JSON Schema published for editors, SOPS and age for secrets, versioned migrations | Hydra/OmegaConf (ML-oriented); generated-only YAML (the MRL failure) |
| D7 | Web UI | v1 NiceGUI plus viser for speed; v2 React/Vite plus urdf-loader if the UI becomes a product | Streamlit (poor for control panels) |
| D8 | Auth | Local accounts plus API tokens in the daemon; OIDC via Authlib to Authentik, Auth0 or Google; separate credential for bus auth | fastapi-users is in maintenance mode; evaluate before depending on it |
| D9 | Observability | structlog JSON, OpenTelemetry traces and metrics, Prometheus scrape, MCAP recording; Grafana Alloy or Prometheus plus Loki plus Grafana on a second host | ros2_tracing (LTTng, Linux only, ROS-bound) |
| D10 | Agent and LLM | Tool registry exposed as MCP with strict JSON schemas; provider-agnostic loop; cloud fast-tier model for conversation (300 to 600 ms to first token) with a local 3B to 4B model via llama.cpp as offline fallback (2.5 to 5 s turns); VLM off the Pi (cloud or LAN GPU); sim pre-flight and a supervisor outside the LLM for motion tools | Raw topic-level MCP (`ros-mcp-server`) is unguarded; VLA models need feedback servos and a GPU (document 06) |
| D15 | Voice pipeline | Edge front end on the robot (ReSpeaker XVF3800 echo cancellation, openWakeWord, Silero VAD, Moonshine or sherpa-onnx STT, Piper or Kokoro TTS) orchestrated by Pipecat; build the brain client against the OpenAI Realtime protocol so a LAN GPU running Hugging Face speech-to-speech can replace the cloud later | Chrome-based ear (MRL); Vocode (dormant); LiveKit (heavier) |
| D16 | Depth and body tracking | OAK-D-Lite (already in the InMoov BOM) for depth and on-camera inference; MediaPipe Pose on the eye cameras as the NITE replacement; Kinect retired or moved to a LAN box | Kinect v1 on the Pi (libfreenect source build, no Pi 5 reports) |
| D11 | Gesture format | Keyframe timelines as data plus a Python compatibility shim | Python-only gestures (no editing, blending or preview) |
| D12 | Kinematics library | Pinocchio with pink for IK on the Pi; ikpy as the pure-Python fallback; mink inside MuJoCo | MoveIt (heavy, worst on under-actuated arms) |
| D13 | Robot model | URDF/xacro per robot, meshes in git LFS or a separate assets repo (CC BY-NC propagates from InMoov meshes) | DH tables only (what MRL has) |
| D14 | Packaging | uv plus pyproject, one monorepo with workspace packages (core, zones, plugins, ui), pip-installable plugins with entry points | colcon |

## 7. Suggested phasing

| Phase | Goal | Exit criterion |
|---|---|---|
| 0 Spike (weeks) | Zenoh plus FastAPI daemon, Python MrlComm bridge driving one existing Mega, one servo entity with calibration YAML, MuJoCo twin of the head from the InMoov URDF, viser view | Move the head in sim and on hardware from the same CLI command and REST call |
| 1 Platform core | Zone model and discovery, tool registry with REST, CLI and MCP, auth, structured logging and metrics, calibration wizard v1 (slow approach, soft limits), config layering and migrations | Head and one arm calibrated through the UI; config diff reviewed in git |
| 2 Capability parity | Gesture timelines plus shim running the 223 gestures, motion service with blending and interruption, FK/IK with reach display, voice pipeline, agent with state tools and sim pre-flight, VLM scene description, Kinect and eye cameras | A spoken request moves the robot after sim pre-flight; "how are you" answered from the state store |
| 3 Hardening and reach | Klipper-style firmware on Teensy or Mega, bus-servo backend, OpenTelemetry forwarding, OIDC, plugin SDK and docs, ROS 2 adapter, Spot Micro zone set and gait plugin | Spot Micro walks in MuJoCo and on hardware using the same platform |

## 8. Parity checklist against MyRobotLab and InMoov2

Items the platform must re-provide (from documents 01 and 03), with the mapping:

- One-click part start/stop: zone enable/disable with health and power state.
- Servo panel with limits, rest, speed, sweep, save: calibration wizard plus entity panel generated from the schema.
- Capture gesture to code: capture to keyframe timeline, exportable to Python.
- `moveHead`/`moveArm`/`moveHand`/`moveTorso`/`setXSpeed`/`rest`/`speak`: compatibility shim over the motion and speech tools.
- FSM states (boot, wake, idle, setup, sleep, power_down) with heartbeat, inactivity and PIR wake: a behaviour plugin over the state store.
- Random "life" micro-motion with per-joint ranges: a behaviour plugin.
- Ear, chatbot, mouth contract with mute while speaking: the voice pipeline.
- AIML `<oob>` actions and system-event narration: tool calls and state-change subscriptions.
- Per-locale bots, wake words and voices: config, not duplicated files.
- Head and eye tracking with PID: a perception plugin writing a target to the motion service.
- OakD and YOLO classifications, VLM descriptions: perception plugins writing to the world model.
- NeoPixel ring, PIR, ultrasonics, finger sensors: entities on zone nodes.
- Virtual Arduino for tests: the simulator backend and a protocol emulator generated from the same schema.
- Save and load config sets: named robot instances in git.

## 9. Risks

| Risk | Mitigation |
|---|---|
| Scope: building a platform instead of a robot | Phase 0 must move real hardware in weeks; every phase ends on the robot |
| Python motion-loop jitter | Time-stamped setpoints executed on the MCU; bus servos; Rust spine seam |
| Kinect v1 driver rot | Verify libfreenect on the chosen OS early; keep OAK-D or a depth camera as the fallback |
| Mesh licensing (CC BY-NC) | Keep meshes out of any distributed package; document provenance |
| Library churn (dora, fastapi-users, viser) | Pin versions; keep each behind a thin interface |
| Breaking the robot during calibration | Default conservative ranges; wizard requires feedback or current sensing before enabling torque beyond defaults |
| Single-maintainer upstreams (Kinect ROS driver, whisper_ros) | Prefer plain Python libraries over ROS wrappers |
| Local conversation latency (2.5 to 5 s per turn on a Pi 5) feels broken | Cloud fast tier by default; scripted fast paths; motion on end-of-speech; Jetson or LAN GPU as an upgrade path behind the Realtime protocol |
| Licensing mix: Piper is GPL-3.0, Ultralytics YOLO is AGPL, openWakeWord models and InMoov meshes are CC BY-NC | Decide the platform license early; keep GPL and AGPL components behind process boundaries or optional plugins; never vendor the meshes |
| Model and API churn (model ids, pricing, forced tool choice behaviour) | Provider-agnostic agent loop; re-verify provider facts at spec time rather than trusting cached references |

## 10. What to read before the spec session

Documents 01 to 06 in order, then the reference project list in document 05 section H and document 06, then the open questions in document 08.
