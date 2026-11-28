# 05. Landscape: Platforms, Middleware, MCU Protocols, Simulation and Web Stack (non-ROS)

> Direction update, 2026-11-09: [HEW-ADR-0001](../docs/decisions/0001-ros2-first-integration.md) establishes first-class ROS 2 integration and heavy early reuse, with other platform and custom providers added incrementally. The custom-core recommendation below is historical. This survey remains useful for complementary capabilities and experiments; it does not select Hewnity's runtime, bus, or plugin mechanism.

Research session 1 of the MyRobotLab replacement project. Date: 2026-10-17.
This document surveys everything outside ROS 2 that could serve as the core, the bus, the microcontroller protocol, the simulator or the web stack. Version, date and license claims were checked against GitHub API metadata, PyPI and official pages on 2026-10-17; numbered citations point to the sources list at the end of the detailed report.

## Key takeaways

1. **Nothing off the shelf is a drop-in MyRobotLab replacement.** No project is simultaneously Python-first, Pi-native, hobby-servo-aware, self-hosted and alive. The job is to assemble, and two reference architectures are worth copying closely: Pollen's **Reachy Mini** (Python SDK over a FastAPI/WebSocket daemon on a Pi 4, Feetech bus servos driven from Rust, MuJoCo backend behind the same joint API, apps installed from a dashboard; Apache-2.0) and **Home Assistant** (entities, state machine, actions with permission checks, UI config flows with versioned migrations, OAuth2 helper, pip-installable integrations).
2. **Viam is the only complete commercial "robot OS"** with Python SDK, web app, auth and module registry, but the server is AGPL-3.0 and config is cloud-first with a 60-day offline grace. **K-Scale KOS is dead** (company wound down November 2025). **Poppy/pypot is unmaintained** (GPL, last push 2022). **LeRobot** is a learning library with a good motor-bus abstraction and prefix-based plugin discovery, not a runtime.
3. **Rust runtimes exist and are maturing fast.** dora-rs hit 1.0 GA on 2026-09-02 (Rust dataflow, Python nodes, Arrow shared memory, Zenoh and ROS 2 bridging in tree). copper-rs 1.3 (2026-10-15) is a deterministic Rust runtime with log/replay and bare-metal reach but has no Python bindings, so Python would sit beside it over Zenoh or gRPC. Pollen's `rustypot` crate drives Feetech and Dynamixel buses from Rust.
4. **Zenoh is the strongest bus pick** for a Python brain plus optional Rust core plus MCUs plus later ROS 2 bridging: Rust core, aarch64 Python wheels, TLS/mTLS, user/password auth and ACLs, `zenoh-pico` for ESP32/Pico/Zephyr/Arduino (no Teensy port yet). MQTT (Mosquitto 2.1) is the pragmatic second for low-rate telemetry and every MCU; NATS if you prefer a classic broker with JWT/NKey auth; iceoryx2 has no aarch64 wheel yet and is same-host only.
5. **Klipper's host-to-MCU protocol is the MrlComm analog done right** and the thing to copy for any Arduino/Teensy layer: a compiled data dictionary fetched at connect, VLQ-framed messages with CRC16 and sequence numbers, host-side clock sync, per-object ids, time-stamped queued setpoints, config CRC and fail-safe defaults. Telemetrix is the nearest ready-made Firmata replacement but is AGPL and has no Teensy build.
6. **Serial bus servos with feedback are the real upgrade path.** Feetech STS3215 (12-bit encoder, position/load/voltage/current/temperature feedback, roughly $15-25) is what LeRobot SO-100/101 and Reachy Mini use; one or two USB-TTL adapters from the Pi can address 50 servos with no Arduino at all, and feedback is what makes safe calibration possible. Hobby PWM servos can stay on PCA9685 boards or a Teensy 4.1 (35 PWM pins, about 30 servos practical).
7. **The Nervo board is passive routing.** It is a Mega shield breaking pins out to ribbon cables with XT60 power and per-section voltage bridges; any Mega-footprint board or a Teensy on an adapter can replace the Mega if the firmware maps the same pins.
8. **MicroPython has an official Teensy 4.1 build** (v1.29.0, 2026-08) and CircuitPython builds for it with caveats; fine for prototyping sensors, but 20-plus servos with tight timing should stay in C++.
9. **MuJoCo 3.16 is the least-effort simulator**: Apache-2.0, aarch64 wheels, loads URDF directly, `mink` for IK on top; Reachy Mini's backend. Gazebo Jetty is viable standalone but fiddly without ROS; Genesis 1.0 is GPU-oriented; PyBullet is inactive; Isaac Sim needs an RTX 4080. For the browser twin, **viser** (Python to three.js, URDF extra) or **urdf-loader** (three.js); **Rerun 0.39** has built-in URDF and is the best timeline debugger.
10. **Models exist.** A current InMoov xacro/URDF with ros2_control and gz-sim (Lucy-Robotics, formerly Sentience-Robotics, GPL code, CC BY-NC meshes) and Spot Micro xacro (mike4192, MIT; Coldport ROS 2 port active). Expect to re-measure joint origins against your own build.
11. **Web stack is settled Python tooling**: FastAPI plus Pydantic v2 (one schema for REST, config and CLI), Typer CLI, `fastapi-users` or Authlib for local accounts plus OIDC (Authentik is a lighter self-hosted IdP than Keycloak), OpenTelemetry SDK (traces and metrics stable, logs still in development), `structlog`, Prometheus client, MCAP via the MIT Foxglove SDK, `pydantic-settings` with layered YAML (robot, calibration, secrets via SOPS and age), `pluggy` plus entry points for plugins.

## Suggested path from this survey

Build the pure-Python platform on Zenoh with a strict joint-backend interface (hardware and MuJoCo behind the same API, as Reachy Mini does), add a Rust "spine" only when a 1 kHz loop or safety case demands it, and keep a ROS 2 bridge as an optional feature flag so MoveIt and Gazebo can be borrowed without adopting ROS 2 wholesale.

---

# Detailed report (agent-produced, URL-cited)


Research date: 2026-10-17. All version/date/license claims were checked against GitHub API metadata, PyPI JSON, or official pages on that date; numbered citations point to the Sources list at the end. "Pushed" = last push to default branch per GitHub API.

## 0. Headline findings

1. **There is no off-the-shelf "MyRobotLab replacement" that is Python-first, Pi-native, hobby-servo-aware, and self-hosted.** The closest *reference architectures* are Pollen's **Reachy Mini** (Python SDK over a FastAPI/WebSocket daemon on a Pi 4, Feetech bus servos driven by a Rust layer, MuJoCo sim backend, apps as installable packages) and **Home Assistant** (entity/state-machine model, config flows, OAuth helper, pip-installable integrations). Neither is a drop-in, but both are worth copying from.
2. **Viam** is the only complete commercial "robot OS" with a Python SDK, web app, auth and module registry, but viam-server is AGPL-3.0 and the configuration/fleet experience assumes app.viam.com (local config is possible, cloud-cached config expires after 60 days). **K-Scale KOS is dead** (company wound down Nov 2025; repo last pushed May 2025).
3. For the bus, **Zenoh** is the strongest single pick for "Python brain on Pi + optional Rust core + MCUs + later ROS 2 bridging": Rust core, first-class Python wheels for aarch64, built-in TLS/mTLS, user/password auth and ACLs, and `zenoh-pico` for ESP32/Pico/Zephyr/Arduino (no Teensy port, though). **MQTT (Mosquitto 2.1)** is the pragmatic second pick for low-rate telemetry and MCUs; **NATS** is a good alternative to Zenoh if you prefer a classic broker with JWT/NKey auth. **iceoryx2** has Python bindings but no aarch64 Linux wheel yet and is same-host only.
4. For the MCU layer, **Klipper's host–MCU protocol** is the best-designed analog of MrlComm to copy (compiled data dictionary, VLQ-encoded framed messages with CRC+sequence, host-side clock sync, config CRC, `oid` objects, scheduled commands). **Telemetrix** is the closest ready-made replacement for Firmata/MrlComm but is AGPL-3.0 and has no Teensy build. The real upgrade path is **serial bus servos with feedback (Feetech STS3215)** — the same servos Reachy Mini and LeRobot use — driven straight from the Pi via a USB bus adapter, which removes the Arduino/Mega layer entirely for new joints.
5. For simulation, **MuJoCo 3.16** (Apache-2.0, aarch64 wheels, loads URDF directly, `mink` IK on top) gives "run tests when the robot is disconnected" with the least effort; existing **InMoov URDF/xacro packages** (Lucy-Robotics/inmoov_urdf, active Oct 2026) and **Spot Micro xacro** (mike4192) provide the models. For a browser twin inside a Python web UI, **viser** (Python → three.js, URDF extra) and **urdf-loader** (three.js) are the low-effort choices; **Rerun 0.39** has built-in URDF and is the best timeline debugger.

---

## A. Complete robot platforms / "robot OS" alternatives

### Viam (viam-server + SDKs)
- **What**: Go `viam-server` (RDK) exposing components/services over gRPC/WebRTC; modules (drivers) are pulled from a registry; web app for config, fleet, data sync; SDKs in Python/Go/TS/C++/Flutter. Micro-RDK (Rust) runs on ESP32 [1][2][3].
- **License**: rdk and micro-rdk are **AGPL-3.0**; the Python SDK is Apache-2.0 (`viam-sdk` 0.84.0, 2026-10-06, has aarch64 wheels) [1][2][4].
- **Activity**: rdk pushed 2026-10-16, 178 stars (Go) [1].
- **Cloud dependence**: viam-server "handles all gRPC and WebRTC communication for connecting machines to the cloud"; config is cached locally and usable for up to 60 days; you can start with `viam-server -config file.json`, but the docs frame the local file as a cached copy of the cloud config, and module lifecycle checks for updates "if online" [3][5]. Treat it as cloud-first with an offline grace mode, not as a self-hosted platform.
- **Fit**: Strongest commercial feature set (auth, web UI, modules, data pipeline). Weak fit if you want everything self-hosted and version-controlled in git; AGPL on the server matters only if you distribute modified servers.

### K-Scale Labs KOS / K-Bot — discontinued
- KOS: Rust "configurable framework for robot firmware", gRPC services, `pykos` Python client, platform features selected via Cargo (`-F kos-kbot`), MIT [6]. KOS last pushed **2025-05-26**, 75 stars; `pykos` 0.7.10 published the same day [7][8].
- The company cancelled K-Bot pre-orders, laid off most staff and released its IP (hardware CERN-OHL-S-2.0, software MIT) in **November 2025** after failing to raise [9][10]. Useful only as a code reference for a Rust gRPC actuator/IMU service layout.

### Pollen Robotics — Reachy 2 SDK and Reachy Mini (the most relevant reference)
- **Reachy 2** (full-size humanoid): full dev stack open-sourced April 2025: ROS 2 Humble + ros2_control, **low-level control in Rust**, Python SDK over gRPC (`reachy2-sdk-api` protobufs), Gazebo sim with MuJoCo "forthcoming", one-line Docker image [11][12]. `reachy2-sdk` 1.0.15 (2025-10-29), Apache-2.0, repo pushed 2025-11-26 [13][14].
- **Reachy Mini** (2025, Hugging Face era): `pollen-robotics/reachy_mini` Apache-2.0 (hardware CC BY-SA-NC), pushed 2026-10-16, 1.5k stars; PyPI `reachy-mini` 1.12.0 (2026-10-15), Python ≥3.11 [15][16][17]. Architecture: a **daemon** does hardware I/O and exposes a **FastAPI REST API with WebSocket** state streaming; the Python SDK wraps that API (a third-party Go client was generated from the daemon's OpenAPI schema); backends are `RobotBackend` and `MujocoBackend` so the same code runs in sim [18][19]. Wireless model runs the daemon on a **Raspberry Pi 4 CM (4 GB)**; camera goes out via GStreamer `webrtcsink` with H.264 HW encode [18][19]. Motors: **Feetech STS3215 (protocol v1) plus Dynamixel XL330 (v2) on one bus**, driven by Pollen's Rust `rustypot` crate [20][21]. Apps are packaged as Hugging Face Spaces and installed from the robot dashboard in one click [15].
- **Fit**: This is essentially the architecture the user is describing (Python SDK + daemon + REST/WS + MuJoCo twin + Rust servo bus), scaled to a 9-DoF head. Copy the layering; the code is Apache-2.0.

### Poppy project / pypot
- Python framework for Dynamixel-based robots with CoppeliaSim (V-REP) support; **GPL-3.0**; last pushed **2022-05-02**; declares Python 3.6–3.9 [22]. Historically important (motor/primitive/behaviour abstractions, REST server, Snap! blocks) but effectively unmaintained. Read for its `Robot`/`Primitive` design; don't depend on it.

### Hugging Face LeRobot — is it a platform?
- Apache-2.0, 28k stars, pushed 2026-10-17; v0.6.1 (2026-08-03), Python ≥3.12 [23][24]. It is a *learning* library with a hardware abstraction, not a runtime: `Robot`, `Teleoperator`, `Camera`, policy and env types are discovered as **plugins by package-name prefix** (`lerobot_robot_*`, `lerobot_teleoperator_*`, `lerobot_camera_*`, env packages self-register) [24][25]. Motor layer talks directly to Feetech and Dynamixel SDKs; v0.5.0 (Mar 2026) added Unitree G1 and CAN-bus motor control; v0.6.0 (Jul 2026) completed the five-type plugin system [25][26].
- **Fit**: Not a runtime (no bus, no web UI, no auth), but its motor-bus abstraction and plugin discovery are worth copying, and keeping your joint API compatible with `lerobot`'s `Robot` interface buys you data recording and policy training for free.

### dora-rs (Dataflow-Oriented Robotic Architecture)
- Rust dataflow middleware; nodes in Rust/Python/C/C++; graph in YAML; zero-copy shared memory with Apache Arrow; Apache-2.0; 4.0k stars; pushed 2026-10-17 [27]. **v1.0.0 GA shipped 2026-09-02**, v1.1.0 on 2026-10-08 (hardening); 1.0 added request/reply services, actions (goal/feedback/result), streaming, fault tolerance, record/replay and cluster management; Zenoh and ROS 2 bridging are in-tree [28][29]. PyPI `dora-rs` 1.1.0 requires Python ≥3.11, aarch64 wheels available [30].
- **Fit**: Good "Rust core + Python nodes" story with the least friction; it is a dataflow runtime, not a platform (you still build config, web, auth). Claims of 10–17× over ROS 2 Python are the project's own [27].

### copper-rs
- Rust "runtime for building, running, recording, and deterministically replaying static robot task graphs, from Linux to bare metal"; RON config wired at compile time; unified `.copper` log with time-travel replay; PTP clock sync; ROS 2 interop via Zenoh; bare-metal/no_std targets (STM32H7 demo); Apache-2.0; 1.5k stars; pushed 2026-10-17 [31][32]. 1.0.0 on 2026-07-02, 1.1 Aug 2026, 1.2 Sep 2026, **1.3 on 2026-10-15** [33][34]. Requires Rust 1.96+. **No Python bindings are documented** (README and site mention none) [31][34]. A `cu_feetech` crate exists for Feetech STS/SCS bus servos [35].
- **Fit**: Excellent for a deterministic Rust servo/safety core; Python would sit *beside* it over Zenoh, not inside it.

### OpenRR (Open Rust Robotics)
- Apache-2.0, 607 stars, pushed 2026-01-11; crates still 0.1.0 (>3 years old); README says "heavily under development"; backends are ROS 1 and `urdf-viz` [36][37]. Its sibling crates `k` (kinematics), `urdf-rs`, `urdf-viz` are the useful parts [36].

### Mycroft / OpenVoiceOS as an "assistant platform" model
- `ovos-core` Apache-2.0, pushed 2026-10-08, 3.7.4a1 on PyPI (2026-10-08); RaspOVOS Pi image (bookworm arm64, 2026-07-12) [38][39]. Skills are **pip packages (`ovos-skill-*`) discovered by periodic scan**; plugin families for STT/TTS/wake-word/PHAL/pipeline/solvers [38]. The **message bus is a WebSocket at `ws://127.0.0.1:8181/core` with no authentication**; docs say keep it on loopback and use HiveMind for remote access [40]. Lesson: an unauthenticated local bus plus an authenticated edge gateway is a workable pattern, but design auth in from day one rather than bolting on a HiveMind later.

### Home Assistant as an architectural model
- Core is a Python app: integrations turn devices into **entities**; entities write to a **state machine** that fires `state_changed`; **actions** (`light.turn_on`) are permission-checked then dispatched; heavy protocols (Z-Wave JS, MQTT, Matter) run as separate processes; on HA OS a **Supervisor** runs Core and add-ons in containers [41]. Integrations are set up via **config flows** (UI-driven, producing persisted **config entries** with options/reconfigure/subentries) or YAML; an **OAuth2 helper** handles authorization, token storage and refresh with either shipped or user-supplied application credentials [42][43].
- Why it matters for you: entity/state/action is exactly the servo/sensor/behaviour triad; config entries give you "safe calibration" (per-device persisted config with versioned migrations); the OAuth helper and add-on model show how to keep auth and heavy services out of the core.

---

## B. Middleware / message bus

### Candidates
- **Zenoh** (Rust; Eclipse, EPL-2.0/Apache-2.0): pub/sub + queries + storage; router/peer/client modes; `eclipse-zenoh` Python 1.10.1 (2026-09-07) with aarch64 wheels [44]; 1.8 (Mar 2026), 1.9 (Apr 2026), 1.10 (Aug 2026) [45][46]. Security: TLS and mTLS, user/password auth, ACLs keyed on interface/cert CN/username (1.8 moved ACL to a TOML `[access_control]` block; ACL changes need a restart) [46][47][48]. `zenoh-pico` (C, EPL-2.0/Apache-2.0, pushed 2026-10-16) runs on Unix, Zephyr, Arduino, ESP-IDF, MbedOS, FreeRTOS, OpenCR and **Raspberry Pi Pico (UART serial and experimental USB-CDC links)**; TLS/mTLS in client mode since 1.6 (Oct 2025); **Teensy/i.MX RT is not listed** [49][50][51]. ROS 2: `rmw_zenoh_cpp` is packaged in binary releases from Kilted; Fast DDS remains the default; `zenoh-bridge-ros2dds` is a separate bridge [52][53].
- **iceoryx2** (Rust; Apache-2.0 OR MIT): true zero-copy shared-memory IPC with pub/sub, request/response, events, blackboard; 0.10.0 (2026-09-18); Python bindings marked done, but **PyPI wheels only for Linux x86-64, Windows, macOS arm64 — no aarch64 Linux wheel** (source build on the Pi) [54][55]. Same-host only; pair it with Zenoh for the network hop.
- **NATS** (Go server; Apache-2.0): core pub/sub + JetStream persistence; `nats-py` 2.16.0 (2026-09-16, pure Python) [56]; NKeys/JWT decentralized auth, TLS; server runs on a Pi (piwheels builds `nats-server-bin` 2.12.x for armv7) [57][58]. No MCU clients worth naming; use MQTT for that (NATS can ingest MQTT).
- **MQTT / Mosquitto** (C; EPL/EDL): Mosquitto **2.1.0 (2026-01-29), 2.1.2 (2026-02-09)**: built-in web UI, new plugin system, OpenSSL ≥3 required, `acl_file`/`password_file` deprecated for 3.0 [59][60]. `paho-mqtt` 2.1.0 (Apr 2024, pure Python) [61]. Every Arduino-class MCU has a client (PubSubClient, ArduinoMqttClient; QNEthernet on Teensy 4.1). Topic/payload model, no RPC, no types unless you add them.
- **ZeroMQ** (`pyzmq` 27.2.0, 2026-08-20, aarch64) [62]: brokerless sockets; you build discovery, auth (CurveZMQ) and serialization yourself. Fast, but it is a toolkit, not a bus.
- **gRPC** (`grpcio` 1.84.0, 2026-09-14, aarch64) [63]: typed RPC + streaming, TLS/mTLS, great for a Rust-core ↔ Python API boundary (Reachy 2, KOS, Viam all use it). Not pub/sub; no MCU reach.
- **WebSocket + JSON**: what OVOS and MRL do; trivially debuggable and browser-native; make it your *edge* API (FastAPI), not your internal bus.
- **DDS standalone**: `cyclonedds` Python 11.0.1 (2026-03-20), EPL-2.0/BSD-3; **no aarch64 wheels** (source build) [64]. Only worth it if ROS 2 compatibility without an rmw is the goal; otherwise Zenoh.
- **Schemas**: Protobuf (gRPC-native, Foxglove/MCAP-native), FlatBuffers/Cap'n Proto (zero-copy, better in Rust than Python), CBOR (compact JSON, nice for MCUs and Zenoh payloads), Apache Arrow (dora's choice for arrays/images). Pragmatic: Pydantic models → JSON Schema for config/REST; Protobuf or CBOR for bus payloads; Arrow for camera frames if you go dora.

### Comparison (hobby humanoid, Pi 5 brain, Teensy/ESP I/O, ~50 servos, 2 eye cams + Kinect)

| | Zenoh | iceoryx2 | NATS (+JetStream) | MQTT (Mosquitto) | ZeroMQ | gRPC | WS+JSON | CycloneDDS |
|---|---|---|---|---|---|---|---|---|
| Latency (Pi, local) | sub-ms to ~1 ms; SHM transport optional | lowest (zero-copy) | ~ms via broker | ms via broker | sub-ms | ms (HTTP/2) | ms | sub-ms |
| Python ergonomics | good (`eclipse-zenoh`, async) | new, fewer examples | very good (asyncio-native) | very good (paho) | very good | good (codegen) | trivial | fair |
| aarch64 wheel | yes [44] | **no** [55] | pure py [56] | pure py [61] | yes [62] | yes [63] | n/a | **no** [64] |
| MCU reach | zenoh-pico: ESP32, Pico, Zephyr, Arduino, OpenCR; serial/USB link; no Teensy [49][50] | none | none | everything (PubSubClient etc.) | rare | none practical | ESP/Teensy via libs | micro-ROS only |
| Auth/encryption | TLS, mTLS, user/pass, ACL [47][48] | OS perms only | TLS, NKeys/JWT, accounts [57] | TLS, user/pass, ACL, plugins [59] | CurveZMQ (DIY) | TLS/mTLS, per-call creds | TLS + your own auth | DDS-Security (heavy) |
| Discovery | gossip/multicast scouting, routers | local only | client→server | client→broker | none | none | none | multicast |
| Persistence | storages plugin (mem/RocksDB) | no | JetStream streams/KV | retained msgs only | no | no | no | durability QoS |
| Observability | admin space, REST plugin | CLI tools | monitoring HTTP, nats-top | `$SYS` topics, 2.1 web UI | none | OTel interceptors | your logs | limited |
| ROS 2 path | rmw_zenoh / bridge-ros2dds [52][53] | (rmw_iceoryx2 experimental) | none | mqtt bridges | none | none | rosbridge | native |

**Recommendation**: (1) **Zenoh** as the single internal bus (Python ↔ optional Rust core ↔ ESP32/Pico nodes via zenoh-pico; cameras as Zenoh pub with SHM on-host), with TLS+user/pass enabled from day one; (2) **MQTT** only if you keep Arduino/Teensy boards speaking a simple protocol, or want Home-Assistant-style integration of the robot into a house network. If you dislike Zenoh's "router vs peer" learning curve, **NATS** is the simpler broker with first-class auth; it just gives up MCU reach and the ROS 2 bridge.

---

## C. MCU / firmware protocol designs worth copying

### Klipper host–MCU protocol (the MrlComm analog done right)
- MCU firmware declares commands with `DECL_COMMAND("name oid=%c value=%c")` and responses via `sendf()`; the build generates a **data dictionary** (command/response IDs, enumerations, constants, version) stored zlib-compressed on the MCU and fetched by the host with `identify` at connect time, so the host adapts to whatever firmware is flashed [65].
- Wire format: VLQ-encoded command ID and parameters; blocks framed as `len | seq | payload | CRC16 | 0x7e`, ≤64 bytes, 4-bit sequence; host→MCU is acked/nak'd with retransmit and a TCP-like sliding window; MCU→host has no retransmit (host re-requests) [65].
- Timing: host converts its 64-bit time to each MCU's 32-bit clock via a moving linear regression updated by `get_clock` every ~1 s; commands like `queue_digital_out`/`queue_pwm_out`/`queue_step` carry an absolute `clock`; the host allocates `oid`s, sends `config_*` commands, then `finalize_config crc=` — the MCU persists the CRC so the host can detect a stale config at reconnect; digital outputs revert to `default_value` on shutdown and `max_duration` forces the host to keep re-arming heaters [66][67]. Repo GPL-3.0, pushed 2026-10-13 [68].
- **What to copy for servos**: data-dictionary handshake, framed+CRC+seq serial, host-side clock model, `oid` per servo/sensor, **time-stamped queued setpoints** (so multi-board motion is synchronized to one timeline rather than "send and hope"), config CRC, fail-safe defaults.

### Firmata / ConfigurableFirmata vs MrlComm
- ConfigurableFirmata LGPL-2.1, pushed 2025-12-26, v3.2.0 added Uno R4; the maintainer is turning off firmatabuilder.com; protocol spec at 2.8.0 [69][70]. `pymata4` is frozen/maintenance mode (1.15, Jan 2022) and its author points to Telemetrix [71].
- Pros: standard, many clients. Cons: 7-bit MIDI-derived SysEx encoding, no time-stamped scheduling, no feedback-servo model, polling-heavy. MrlComm's main advantages over Firmata (device-oriented messages, servo speed ramps on-board) are things you'd re-implement anyway.

### Telemetrix (Alan Yorinks)
- Python client (`telemetrix` sync, `telemetrix-aio` asyncio) + per-board server firmware. Features: digital/analog I/O, PWM, servo, I2C, SPI, OneWire, DHT, HC-SR04 sonar, AccelStepper; "designed to be user extensible" [72]. Boards: Arduino-core + STM32 Black Pill (serial), ESP8266/ESP32 (WiFi/BLE), Pico/Pico 2W, Uno R4; **Teensy is not listed** (Telemetrix4Arduino may compile under Teensyduino, unverified) [72][73]. Activity: `telemetrix` pushed 2026-07-27, `telemetrix-aio` 2026-07-29; PyPI `telemetrix-aio` 1.25 (2024-10-26); Telemetrix4Esp32 3.2.0 (2026-06-28) [74][75]. **License is AGPL-3.0** for both client and firmware [74] — fine for personal use, but a consideration if you publish a platform.

### Serial bus servos with feedback — the real upgrade path
- **Feetech STS3215** (TTL half-duplex, 38.4 kbps–1 Mbps, IDs 0–253, 12-bit magnetic encoder = 4096 steps/rev, feedback of position/speed/load/voltage/current/temperature, 7.4 V ~19–20 kg·cm or 12 V ~30 kg·cm variants, ≈$15–25) [76][77]. Used by LeRobot SO-100/101, Reachy Mini (with XL330), and supported by `rustypot` (Rust), `cu_feetech` (Copper), LeRobot's Feetech bus, and the Waveshare bus driver board + Python tutorials [20][21][35][78]. For an InMoov, STS3215 is a plausible drop-in for ~MG996R-class joints; bigger joints (shoulder) need higher-torque bus servos (Feetech 12 V STS/ST families, Dynamixel XM) or stay on hobby servos.
- **Dynamixel** (`dynamixel-sdk` 4.1.0, 2026-09-14, Apache-2.0; XL330/XL430 are TTL, Protocol 2.0, sync/bulk read/write) [79][80]. More expensive, best tooling.
- **Hiwonder/LewanSoul LX-16A** (115200 bps, proprietary protocol, feedback of position/temperature/voltage; `pylx16a` 1.1.1 from 2022, Python ≥3.10) [81][82]. Cheap, weaker software ecosystem.
- Why it matters: feedback servos give you **safe calibration** (read actual position before enabling torque, soft limits in firmware, torque-off on fault), remove the PWM-pin budget problem, and let the Pi talk to 50 servos over one or two USB–TTL adapters.

### Driving hobby PWM servos without an Arduino
- **PCA9685** 16-channel I2C PWM boards from the Pi via `adafruit-circuitpython-servokit` 1.3.24 (2026-04-23) over Blinka; chainable (62 addresses), needs external servo power [83][84]. No feedback, 50 Hz-class resolution; good enough for fingers/face.
- **Pololu Mini Maestro 24** (USB/serial, 0.25 µs resolution, on-board speed/accel limits, up to 333 Hz, scripts); Python via community `maestro.py` (MIT, last pushed 2020) [85][86].

### InMoov "Nervo" board — what it is electrically
- A **shield that plugs over an Arduino Mega** (cuttable to Uno size), breaking the Mega's servo pins out to 14-conductor IDC ribbon cables that feed per-body-part breakout boards (5 required, 3 optional finger-sensor boards). Power enters on **XT60** connectors; solder bridges select servo voltage per section (up to 3 different supply voltages, or bridge all for one), and a 3.3 V/5 V jumper sets the analog reference for finger sensors. A full InMoov needs **two Megas + two Nervo sets (left/right)**, each on USB running MRLComm; RX/TX headers allow up to 3 Nano-class extensions and I2C is broken out for "extra servo drivers" [87]. There is no logic on it beyond passive routing, LEDs and resistor arrays, so any Mega-footprint board (or a Teensy 4.1 on an adapter) can replace the Mega as long as the firmware maps the same pins.

### Teensy 4.1 as a servo controller
- 600 MHz Cortex-M7, 55 digital pins, **35 PWM pins**, 10/100 Ethernet (DP83825 PHY, needs the PJRC Ethernet kit), SD, USB host [88]. `QNEthernet` 0.31.0 (Feb 2025) gives lwIP TCP/UDP/mDNS [89]. Teensyduino `Servo` drives up to 12 servos on any pins; `PWMServo` can use **all PWM pins** but forces 50 Hz on the shared timer group — i.e. roughly 30+ hobby servos per Teensy 4.1 are practical [90]. Ethernet + zenoh-pico (Arduino port, untested on Teensy) or MQTT makes it a networked I/O node instead of a USB-serial one.

### "Python on Teensy"
- **MicroPython** has an official TEENSY41 board (v1.29.0, 2026-08-24, preview 1.30) [91]. **CircuitPython** 10.3.1 builds for Teensy 4.1, but PJRC warns it does not fully support the board's hardware; the mimxrt10xx port is listed as stable in CircuitPython 10.2 notes [92][93]. For 20+ servos with tight timing, C++ (Teensyduino) is the safer path; MicroPython on Teensy is fine for prototyping sensors.

---

## D. Simulation and digital twin

| Engine | Lang/API | License | 2026 status | Pi/ARM | Fit |
|---|---|---|---|---|---|
| **MuJoCo** | C + Python (`mujoco` 3.16.0, 2026-10-14, Py ≥3.10, **aarch64 wheels**) | Apache-2.0 | monthly releases; MJX for GPU | runs on Pi (viewer needs OpenGL) | best effort/benefit; loads URDF directly; Reachy Mini's backend [94][19] |
| **Genesis World** | Python (`genesis-world` 1.4.4, 2026-10-11, Py 3.10–3.13) | Apache-2.0 | 1.0 released 2026-05-27, 30k stars; deterministic CPU/GPU | CPU mode slow; GPU-oriented | impressive but heavy; not for a Pi [95][96][97] |
| **Gazebo (gz-sim 10, Jetty LTS)** | C++ + Python bindings for Actor/Joint/Link/Model/World, SDF bindings | Apache-2.0 | Jetty LTS Sept 2025 → EOL May 2031; bindings built for one Python version per build; 26.04 packaging issue | x86 mainly | standalone use possible but fiddly; best if the other agent's ROS 2 path wins [98][99] |
| **PyBullet** | Python | zlib | 3.2.7 (2025-01-30), maintenance inactive; `pybullet-arm64` fork 3.2.8 (Mar 2026) | source build | avoid for new work [100][101] |
| **Webots** | C++/Python API | Apache-2.0 | R2025a (Jan 2025); nightlies Sept 2026, no R2026 yet; `urdf2webots` | x86 | polished GUI, slower cadence [102][103] |
| **Isaac Sim/Lab** | Python 3.11/3.12 | Isaac Lab BSD-3; Isaac Sim proprietary | Isaac Sim 5.1 needs RTX 4080 16 GB, 32 GB RAM; Isaac Lab develop targets Isaac Sim 6.2 | no | out of scope for this project [104][105] |
| **Drake** | C++/pydrake (1.58.0, 2026-10-15, Py ≥3.12, aarch64 wheels) | BSD-3 | monthly | yes | great kinematics/planning, MeshCat viewer built in; heavier learning curve [106] |
| **O3DE / Unity / Unreal** | C++/C# | Apache-2.0 / proprietary | O3DE has a ROS 2 Gem (25.05 release) | no | rendering-first; overkill [107] |

Browser / lightweight 3D views:
- **viser** (Python → three.js web viewer; 1.1.1, 2026-09-15; Apache-2.0 repo, MIT in PyPI metadata; `viser[urdf]` uses `yourdfpy` + `robot_descriptions`; `viewurdf` 0.3.0 wraps it) [108][109][110]. Easiest way to put a live kinematic twin into a Python web UI.
- **urdf-loader** (three.js, Apache-2.0, pushed 2026-10-16; npm 0.13.1) with a web-component viewer — for a React/Svelte frontend [111][112].
- **Rerun** (`rerun-sdk` 0.39.0, 2026-10-12, MIT/Apache, aarch64; built-in URDF loading; 0.32 made it a "data layer" with a PyTorch dataloader) — best timeline debugger [113][114].
- **Foxglove** SDK (MIT, 0.29.2) writes MCAP locally without an account; the app's Free plan is 10 GB/3 users/5 devices; Studio went closed-source after 1.x [115][116]. `mcap` Python 1.5.0 (2026-09-24) [117].
- **meshcat-python**: MIT, last pushed 2024-05-07, 0.3.2 (Jan 2024) — stable but dormant; Drake embeds its own MeshCat [118].

**Existing models**
- InMoov: `Lucy-Robotics/inmoov_urdf` (GPL-3.0, pushed 2026-10-16: ROS 2 Jazzy xacro, DAE meshes, ros2_control, gz-sim physics) [119]; `inmoov_ros_sim` (Humble URDF, archived 2026-07-09) [120]; `alansrobotlab/inmoov_ros` (original articulated URDF, 2019) and the `MyRobotLab/inmoov_ros` fork [121]. Meshes derived from Gaël Langevin's files are **CC BY-NC**, which propagates to any twin you publish. No MJCF exists; MuJoCo loads URDF (convert meshes to OBJ/STL, add actuators).
- Spot Micro: `mike4192/spotMicro` (MIT, 2.2k stars, xacro → URDF; last pushed 2021) [122]; `Coldport/SpotMicroROS2` (Jazzy on Pi 5, MIT, active Oct 2026) [123]; SpotMicroAI has a PyBullet sim; no MJCF found [124].

**Least-effort "robot disconnected" testing**: MuJoCo + the InMoov URDF (+ `mink` 1.3.0 for IK, aarch64 wheel) behind the same Python joint interface as the hardware backend (exactly Reachy Mini's `RobotBackend`/`MujocoBackend` split), with viser or Rerun as the viewer. Kinematics stack on the Pi: `pin` (Pinocchio 4.1.0, aarch64) + `pin-pink` 4.4.0, or `placo` 0.10.1 (aarch64), or `ikpy` 4.1.0 for pure-Python simplicity [125].

---

## E. Web UI / REST / CLI / auth / observability / config / plugins

- **API**: FastAPI 0.143.3 (2026-10-16) + Pydantic v2 models → OpenAPI + JSON Schema for both REST and config; WebSocket for state streams (Reachy Mini does precisely this) [126][18]. CLI: Typer (Click-based) generated from the same Pydantic models, with `--json` output.
- **Auth**: `fastapi-users` 15.0.5 (2026-03-27, MIT) provides local users + social OAuth2; fix for login-CSRF CVE-2025-68481 landed in 15.0.2; project is in maintenance mode (security/deps only) [127][128]. `Authlib` 1.9.1 (2026-10-14, BSD-3) for OIDC client/provider [129]. Self-hosted IdP on a Pi: **Authentik** (~600 MB idle) is lighter than **Keycloak** (~1.5 GB idle) per vendor comparisons; `fastapi-keycloak-middleware` 1.6.0 (Jan 2026) validates OIDC tokens [130][131]. Practical plan: local accounts + API tokens in the robot, optional OIDC via Authlib against Authentik/Auth0; put bus auth (Zenoh user/pass or mTLS) on a separate credential.
- **Observability**: `opentelemetry-sdk` 1.45.1 (2026-10-06): traces and metrics **stable**, logs still "development" [132][133]; `prometheus-client` 0.26.0; `structlog` 26.1.0 (JSON logs with context vars) [134]. On a Pi: Prometheus + Grafana + Loki run fine on arm64; Grafana Alloy is the single OTel-compatible collector. Record joint/sensor streams to **MCAP** (Protobuf or JSON schemas) and open them in Rerun/Foxglove.
- **Config**: `pydantic-settings` 2.16.0 (2026-10-14, Py ≥3.11) with the `yaml` extra as a settings source; layer `robot.yaml` (git) → `calibration.yaml` (git, per-robot) → `secrets.yaml` (SOPS-encrypted) → env [135]. Hydra 1.3.7 / OmegaConf 2.4.0 are still shipping (Hydra 1.4 rc exists) but are ML-experiment oriented and had a maintainership scare; Pydantic is the better fit for a schema-validated robot config [136]. Secrets: **SOPS** 3.12.2 (Mar 2026, MPL-2.0) with **age** keys keeps encrypted YAML diffable in git [137].
- **Frontend**: React/Vite + `urdf-loader` for a real UI; **NiceGUI** 3.18.0 (2026-10-07, MIT, Vue/Quasar under FastAPI) for a Python-only UI with WebSocket updates; Reflex 0.10.0; Streamlit 1.66.0 is fine for dashboards, poor for control panels [138][139].
- **Plugins**: `pluggy` 1.7.0 (2026-10-15) for hook specs + ordered call chains; `importlib.metadata` entry points for discovery; LeRobot's "package-name prefix" discovery and OVOS's `ovos-skill-*` convention are simpler alternatives [140][141]. Hot reload: watchfiles + re-importing the plugin module while the bus keeps running.

---

## F. Comparison matrix: platform candidates vs requirements

Legend: ● native, ◐ partial / DIY on top, ○ absent, ✗ blocker.

| Requirement | Viam | Reachy Mini stack | LeRobot | dora-rs | copper-rs | KOS | pypot | OVOS model | Home Assistant model |
|---|---|---|---|---|---|---|---|---|---|
| Python-first brain on Pi | ◐ (Go server, Py SDK) | ● | ● | ● (Py nodes) | ○ (Rust only) | ◐ (pykos) | ● | ● | ● |
| MCU/Teensy I/O layer | ◐ micro-rdk (ESP32) | ◐ (Rust bus driver) | ○ | ◐ (write a node) | ● (bare-metal) | ◐ | ○ | ○ | ○ |
| Rust core option | ○ | ● (rustypot) | ○ | ● | ● | ● | ○ | ○ | ○ |
| Version-controlled config | ◐ (cloud JSON) | ◐ | ◐ | ● YAML graph | ● RON | ◐ | ◐ | ● | ● (config entries) |
| Safe calibration | ◐ | ◐ | ● (motor calib) | ○ | ○ | ○ | ◐ | ○ | ◐ (migrations) |
| FK/IK | ◐ (arm service) | ◐ | ○ | ○ | ○ | ○ | ◐ | ○ | ○ |
| 3D sim / twin | ○ | ● MuJoCo backend | ◐ (gym envs) | ◐ | ◐ (Bevy demos) | ◐ (kos-sim) | ◐ CoppeliaSim | ○ | ○ |
| Web UI | ● (cloud) | ● dashboard | ○ | ◐ | ◐ telemetry | ○ | ◐ | ◐ | ● |
| REST + CLI | ● | ● FastAPI | ◐ CLI | ● CLI | ● CLI | ◐ | ◐ | ◐ | ● |
| Easy extensions | ● modules/registry | ● HF Space apps | ● prefix plugins | ● nodes | ◐ crates | ○ | ◐ | ● pip skills | ● integrations |
| Basic auth + OAuth | ● (cloud) | ○ | ○ | ○ | ○ | ○ | ○ | ✗ (none on bus) | ● |
| Logs/metrics forwarding | ● | ◐ | ○ | ◐ | ● log/replay | ○ | ○ | ◐ | ◐ |
| LLM tool-calling | ◐ | ● (HF apps) | ○ | ◐ | ○ | ○ | ○ | ● (persona/solvers) | ◐ |
| License | AGPL server | Apache-2.0 | Apache-2.0 | Apache-2.0 | Apache-2.0 | MIT | GPL-3.0 | Apache-2.0 | Apache-2.0 |
| Alive in 2026 | ● | ● | ● | ● | ● | ✗ | ✗ | ● | ● |
| Self-hosted | ◐ | ● | ● | ● | ● | ● | ● | ● | ● |

Reading: nothing scores across the board. The winning move is to **assemble** — Reachy Mini's layering + Home Assistant's entity/config/auth model, on a Zenoh (or NATS) bus, with MuJoCo/viser for the twin.

---

## G. Three architecture sketches

### (i) Pure-Python platform on Zenoh (or NATS)
```
Pi 5: robotd (asyncio)  ──FastAPI REST/WS (auth: fastapi-users/Authlib)──  browser (React+urdf-loader | NiceGUI+viser)
      ├─ entities: Servo/Joint/Sensor/Camera/Behaviour (Pydantic config, calibration.yaml)
      ├─ kinematics: pinocchio/pink or ikpy ; sim backend: MuJoCo (same Joint API)
      ├─ Zenoh session (TLS + user/pass) ── zenoh-pico nodes (ESP32/Pico) + USB-serial Klipper-style link to Mega/Teensy
      ├─ Feetech/Dynamixel bus driver (pyserial, sync read/write) for feedback servos
      └─ OTel traces/metrics → Prometheus/Grafana ; MCAP recorder → Rerun
```
Pros: one language, fastest to build, full control of config/auth, every library above has aarch64 wheels or is pure Python. Cons: Python servo loop jitter (fine at 50–100 Hz, not for closed-loop torque); camera fan-out costs CPU; you own the MCU protocol. Mitigation: push timing into the MCU (Klipper-style time-stamped setpoints) and keep Python as the planner.

### (ii) Rust core + Python extensions (Zenoh / dora / copper)
```
Rust "spine" (copper-rs or dora runtime, or a plain tokio service):
   actuator bus (rustypot / cu_feetech / Dynamixel), safety limits, watchdog, estop, 1 kHz loops, MCAP/.copper log
   ↕ Zenoh (SHM on-host; TLS off-host)      ↕ gRPC for typed control API (optional, à la Reachy 2/KOS)
Python layer: behaviours, LLM tools, FK/IK planning, FastAPI/web, plugins (pluggy), MuJoCo twin
MCUs: zenoh-pico (ESP32/Pico) or serial to Teensy; or no MCU at all for bus-servo joints
```
Pros: deterministic, safe low level; replay; Python stays expressive; dora gives Python nodes with Arrow zero-copy; copper gives the strongest determinism and bare-metal reach (but no Python bindings — Python only talks over Zenoh/gRPC). Cons: two toolchains, Rust learning curve, copper's RON compile-time graph is rigid for "easy extensions"; dora 1.x is only one month GA.

### (iii) ROS 2-compatible hybrid
```
Python/Rust core as in (i)/(ii) on Zenoh  ──rmw_zenoh (Kilted+) or zenoh-bridge-ros2dds──  ROS 2 tools (RViz, MoveIt, ros2_control, Gazebo)
InMoov/Spot Micro URDF/xacro packages reused directly; Reachy 2-style ros2_control for arms
```
Pros: reuse the existing InMoov ROS 2 (Jazzy) and Spot Micro ROS 2 packages, Nav2/MoveIt, Gazebo; Zenoh makes the bridge cheap. Cons: ROS 2 build/packaging overhead on the Pi, two config systems (your YAML + ROS params), Fast DDS still default so you must configure rmw_zenoh; a Python-only developer will spend time in CMake/colcon. (ROS 2 itself is covered by the other agent.)

**Suggested path**: build (i) with a strict `JointBackend` interface and Zenoh key-space discipline; add the Rust spine from (ii) only when a 1 kHz loop or safety case demands it; keep the bridge from (iii) as an optional feature flag so you can borrow MoveIt/Gazebo without adopting ROS 2 wholesale.

---

## H. Projects to read as code references

| Project | Why |
|---|---|
| https://github.com/pollen-robotics/reachy_mini | daemon + FastAPI/WS + SDK + MuJoCo backend + app packaging; the closest model to copy (Apache-2.0) |
| https://github.com/pollen-robotics/rustypot | Rust Feetech/Dynamixel bus driver, mixed-protocol bus, sync read/write |
| https://github.com/pollen-robotics/reachy2-sdk and https://github.com/pollen-robotics/reachy2-sdk-api | gRPC-fronted Python SDK design for a full humanoid |
| https://github.com/Klipper3d/klipper/blob/master/docs/Protocol.md and MCU_Commands.md | the MCU protocol to copy (data dictionary, framing, clock sync, oids, config CRC) |
| https://github.com/huggingface/lerobot | `Robot`/`Teleoperator`/motor-bus abstractions, prefix-based plugin discovery, Feetech/Dynamixel code |
| https://github.com/dora-rs/dora | YAML dataflow + Python nodes + Arrow SHM; ROS 2/Zenoh bridging |
| https://github.com/copper-project/copper-rs | deterministic Rust runtime, log/replay, `cu_feetech` bridge |
| https://github.com/eclipse-zenoh/zenoh-python and https://github.com/eclipse-zenoh/zenoh-pico | bus + MCU client; TLS/ACL config examples |
| https://github.com/viamrobotics/rdk and https://github.com/viamrobotics/viam-python-sdk | component/service API surface, module registry pattern (study, don't adopt the cloud) |
| https://github.com/MrYsLab/telemetrix-aio and https://github.com/MrYsLab/Telemetrix4Arduino | a working Firmata-replacement protocol; extension pattern (AGPL) |
| https://github.com/home-assistant/core (plus https://contributors.home-assistant.io/architecture/big-picture/) | entity/state/action, config flows, OAuth2 helper, integration manifest |
| https://github.com/OpenVoiceOS/ovos-core | pip-package skill discovery, pipeline/persona plugins, voice stack on a Pi |
| https://github.com/Lucy-Robotics/inmoov_urdf | current InMoov xacro/URDF with ros2_control and gz-sim |
| https://github.com/mike4192/spotMicro and https://github.com/Coldport/SpotMicroROS2 | Spot Micro kinematics, gait, xacro |
| https://github.com/viser-project/viser | Python web 3D with URDF sliders for the twin UI |
| https://github.com/gkjohnson/urdf-loaders | three.js URDF viewer for a React UI |
| https://github.com/rerun-io/rerun | timeline debugging, built-in URDF, MCAP |
| https://github.com/openrr/openrr (k, urdf-rs, urdf-viz) | Rust kinematics/URDF crates if the Rust spine needs FK |
| https://github.com/poppy-project/pypot | historical Python robot/primitive design (GPL, unmaintained) |

---

## Sources

1. https://github.com/viamrobotics/rdk (GitHub API: AGPL-3.0, Go, pushed 2026-10-16)
2. https://github.com/viamrobotics/micro-rdk
3. https://docs.viam.com/reference/viam-server/
4. https://pypi.org/project/viam-sdk/ (0.84.0, 2026-10-06, Apache-2.0)
5. https://docs.viam.com/operate/reference/viam-server/manage-viam-server/
6. https://github.com/kscalelabs/kos
7. GitHub API for kscalelabs/kos: pushed 2025-05-26, MIT, 75 stars
8. https://pypi.org/project/pykos/ (0.7.10, 2025-05-26)
9. https://www.humanoidsdaily.com/news/k-scale-labs-cancels-k-bot-orders-open-sources-all-ip-after-funding-fails
10. https://www.theinformation.com/briefings/exclusive-humanoid-robotics-startup-k-scale-shut-exploring-sale-to-1x-bot-co
11. https://discourse.openrobotics.org/t/reachy-2-humanoid-full-ros-2-dev-stack-now-open-source-one-line-docker-sim-python-sdk/43362
12. https://github.com/pollen-robotics/reachy2-sdk-api
13. https://pypi.org/project/reachy2-sdk/ (1.0.15, 2025-10-29)
14. https://github.com/pollen-robotics/reachy2-sdk (GitHub API: Apache-2.0, pushed 2025-11-26)
15. https://github.com/pollen-robotics/reachy_mini/blob/develop/README.md
16. GitHub API for pollen-robotics/reachy_mini: Apache-2.0, pushed 2026-10-16, 1561 stars
17. https://pypi.org/project/reachy-mini/ (1.12.0, 2026-10-15, Python ≥3.11)
18. https://github.com/pollen-robotics/reachy-mini-desktop-app/blob/develop/CONTEXT.md
19. https://deepwiki.com/pollen-robotics/reachy_mini (client–daemon, RobotBackend/MujocoBackend)
20. https://github.com/pollen-robotics/rustypot
21. https://crates.io/crates/rustypot
22. https://github.com/poppy-project/pypot (GitHub API: GPL-3.0, pushed 2022-05-02)
23. GitHub API for huggingface/lerobot: Apache-2.0, pushed 2026-10-17, 28,233 stars
24. https://pypi.org/project/lerobot/ (0.6.1, 2026-08-03, Python ≥3.12)
25. https://huggingface.co/blog/lerobot-release-v060
26. https://huggingface.co/blog/lerobot-release-v050
27. https://github.com/dora-rs/dora (GitHub API: Apache-2.0, pushed 2026-10-17, 4,012 stars)
28. https://github.com/dora-rs/dora/releases (v1.0.0 2026-09-02; v1.1.0 2026-10-08)
29. https://dora-rs.ai/
30. https://pypi.org/project/dora-rs/ (1.1.0, 2026-10-08, aarch64 wheels)
31. https://github.com/copper-project/copper-rs/blob/master/README.md
32. GitHub API for copper-project/copper-rs: Apache-2.0, pushed 2026-10-17, 1,522 stars
33. https://github.com/copper-project/copper-rs/releases/tag/v1.0.0
34. https://www.copper-robotics.com/ (1.3 released 2026-10-15)
35. https://docs.rs/cu-feetech/latest/cu_feetech/
36. https://github.com/openrr/openrr (GitHub API: Apache-2.0, pushed 2026-01-11)
37. https://crates.io/crates/openrr
38. https://github.com/OpenVoiceOS/ovos-core (GitHub API: Apache-2.0, pushed 2026-10-08)
39. https://pypi.org/project/ovos-core/3.7.4a1/ ; https://github.com/OpenVoiceOS/raspOVOS/releases
40. https://github.com/OpenVoiceOS/ovos-bus-client
41. https://contributors.home-assistant.io/architecture/big-picture/
42. https://developers.home-assistant.io/docs/core/integration/config_flow ; https://developers.home-assistant.io/docs/en/config_entries_index.html
43. https://developers.home-assistant.io/docs/oauth2
44. https://pypi.org/project/eclipse-zenoh/ (1.10.1, 2026-09-07, aarch64 wheels)
45. https://zenoh.io/blog/2026-03-18-zenoh-kiyohime/
46. https://projects.eclipse.org/projects/iot.zenoh/governance (1.8.0 2026-03-16, 1.9.0 2026-04-17)
47. https://zenoh.io/docs/manual/access-control/
48. https://zenoh.io/docs/manual/tls/
49. https://github.com/eclipse-zenoh/zenoh-pico (platform table; GitHub API: pushed 2026-10-16)
50. https://zenoh.io/blog/2025-01-08-introducing-raspberry-pi-pico-support-in-zenoh-pico/
51. https://zenoh.io/blog/2025-10-20-zenoh-imoogi/ (TLS in zenoh-pico)
52. https://docs.ros.org/en/lyrical/Concepts/Intermediate/About-Different-Middleware-Vendors.html
53. https://discourse.openrobotics.org/t/new-zenoh-bridge-for-ros-2/34163
54. https://github.com/eclipse-iceoryx/iceoryx2 ; https://ekxide.io/blog/iceoryx2-0.8-release/
55. https://pypi.org/project/iceoryx2/ (0.10.0, 2026-09-18; no aarch64 Linux wheel)
56. https://pypi.org/project/nats-py/ (2.16.0, 2026-09-16)
57. https://oneuptime.com/blog/post/2026-01-27-nats-security/view ; https://nats-io.github.io/nats.py/
58. https://www.piwheels.org/project/nats-server-bin/
59. https://mosquitto.org/blog/2026/01/version-2-1-0-released/
60. https://www.cedalo.com/blog/introducing-eclipse-mosquitto-2-1 ; https://mosquitto.org/blog/
61. https://pypi.org/project/paho-mqtt/ (2.1.0, 2024-04-29)
62. https://pypi.org/project/pyzmq/ (27.2.0, 2026-08-20)
63. https://pypi.org/project/grpcio/ (1.84.0, 2026-09-14)
64. https://pypi.org/project/cyclonedds/ (11.0.1, 2026-03-20) ; https://github.com/eclipse-cyclonedds/cyclonedds-python
65. https://github.com/Klipper3d/klipper/blob/master/docs/Protocol.md
66. https://github.com/Klipper3d/klipper/blob/master/docs/MCU_Commands.md
67. https://klipper.discourse.group/t/does-it-make-sense-to-actually-sync-mcu-clock-speed/21468 (clocksync history)
68. GitHub API for Klipper3d/klipper: GPL-3.0, pushed 2026-10-13
69. https://github.com/firmata/ConfigurableFirmata/releases ; GitHub API: LGPL-2.1, pushed 2025-12-26
70. https://github.com/firmata/ConfigurableFirmata/issues (firmatabuilder shutdown note) ; https://deepwiki.com/firmata/protocol
71. https://pypi.org/project/pymata4/ (maintenance mode; 1.15, 2022-01-21)
72. https://mryslab.github.io/telemetrix/
73. https://github.com/MrYsLab/telemetrix-esp32 ; https://github.com/MrYsLab/telemetrix-rpi-pico ; https://github.com/MrYsLab
74. GitHub API: MrYsLab/telemetrix (AGPL-3.0, pushed 2026-07-27), MrYsLab/telemetrix-aio (AGPL-3.0, pushed 2026-07-29)
75. https://pypi.org/project/telemetrix-aio/ (1.25, 2024-10-26) ; https://www.arduinolibraries.info/libraries/telemetrix4-esp32 (3.2.0, 2026-06-28)
76. https://github.com/commanderfun/STS3215/blob/main/REGISTER_REFERENCE.md
77. https://indystry.cc/sts3215-best-motors-for-your-next-robot/ ; https://core-electronics.com.au/feetech-sts3215-smart-servo.html
78. https://www.hackster.io/ian-hong/feetech-serial-bus-servo-sts3215-setup-guide-fd16aa
79. https://pypi.org/project/dynamixel-sdk/ (4.1.0, 2026-09-14, Apache 2.0)
80. https://emanual.robotis.com/docs/en/software/dynamixel/dynamixel_sdk/bulk_read_write_tutorial/bulk_read_write_tutorial_python/
81. https://pypi.org/project/pylx16a/ (1.1.1, 2022-04-23)
82. https://ca.robotshop.com/products/hiwonder-hiwonder-lx-16a-full-metal-gear-serial-bus-servo-real-time-feedback-function-rc-robots
83. https://pypi.org/project/adafruit-circuitpython-servokit/ (1.3.24, 2026-04-23)
84. https://learn.adafruit.com/16-channel-pwm-servo-driver/python-circuitpython
85. https://github.com/FRC4564/Maestro (MIT; GitHub API pushed 2020-07-25)
86. https://thepihut.com/collections/adafruit-robotics-cnc/products/pololu-mini-maestro-24-channel-usb-servo-controller-assembled
87. https://inmoov.fr/nervo-board-tutorial/ ; https://inmoov.fr/default-hardware-map/
88. https://pjrc.com/store/teensy41.html
89. https://www.arduinolibraries.info/libraries/qn-ethernet ; https://github.com/ssilverman/QNEthernet
90. https://pjrc.com/teensy/td_libs_Servo.html
91. https://micropython.org/download/TEENSY41/ (v1.29.0, 2026-08-24)
92. https://circuitpython.org/board/teensy41/
93. https://blog.adafruit.com/2026/04/16/circuitpython-10-2-0-rc0-released/
94. https://pypi.org/project/mujoco/ (3.16.0, 2026-10-14, Apache-2.0, aarch64 wheels)
95. https://github.com/Genesis-Embodied-AI/genesis-world (Apache-2.0; pushed 2026-10-16; 30k stars)
96. https://roboticsandautomationnews.com/2026/06/04/genesis-ai-launches-simulation-platform-to-accelerate-robotics-development/102243/
97. https://pypi.org/project/genesis-world/ (1.4.4, 2026-10-11)
98. https://gazebosim.org/docs/latest/releases/ ; https://gazebosim.org/docs/latest/comparison/
99. https://github.com/gazebosim/gz-sim/issues/3833 ; https://github.com/osrf/homebrew-simulation/issues/3600
100. https://pypi.org/project/pybullet/ (3.2.7, 2025-01-30) ; https://snyk.io/advisor/python/pybullet
101. https://pypi.org/project/pybullet-arm64/
102. https://github.com/cyberbotics/webots/releases/tag/R2025a ; https://github.com/cyberbotics/webots/releases
103. https://en.wikipedia.org/wiki/Webots (Apache-2.0 since 2018)
104. https://docs.isaacsim.omniverse.nvidia.com/5.1.0/installation/requirements.html
105. https://isaac-sim.github.io/IsaacLab/develop/source/setup/installation/index.html
106. https://pypi.org/project/drake/ (1.58.0, 2026-10-15) ; https://drake.mit.edu/release_notes/v1.53.0.html
107. https://docs.o3de.org/docs/user-guide/gems/reference/robotics/ros2/ ; https://www.linuxfoundation.org/blog/open-3d-foundation-launches-o3de-25.05.0-release
108. https://github.com/viser-project/viser/releases (v1.1.1, 2026-09-15) ; GitHub API: Apache-2.0
109. https://viser.studio/main/examples/demos/urdf_visualizer/
110. https://pypi.org/project/viewurdf/0.3.0/
111. https://github.com/gkjohnson/urdf-loaders (GitHub API: Apache-2.0, pushed 2026-10-16)
112. https://www.npmjs.com/package/urdf-loader (0.13.1)
113. https://pypi.org/project/rerun-sdk/ (0.39.0, 2026-10-12, MIT OR Apache-2.0)
114. https://rerun.io/blog/data-layer-for-robot-learning ; https://github.com/rerun-io/rerun-loader-python-example-urdf (built-in URDF note)
115. https://foxglove.dev/pricing ; https://docs.foxglove.dev/docs/pricing
116. https://foxglove.dev/blog/using-the-foxglove-sdk-to-generate-mcap ; https://pypi.org/project/foxglove-sdk/ (0.29.2)
117. https://pypi.org/project/mcap/ (1.5.0, 2026-09-24)
118. https://github.com/meshcat-dev/meshcat-python (GitHub API: MIT, pushed 2024-05-07)
119. https://github.com/Lucy-Robotics/inmoov_urdf (GitHub API: GPL-3.0, pushed 2026-10-16)
120. https://github.com/Sentience-Robotics/inmoov_ros_sim (now Lucy-Robotics; archived 2026-07-09)
121. https://github.com/alansrobotlab/inmoov_ros ; https://github.com/MyRobotLab/inmoov_ros
122. https://github.com/mike4192/spotMicro (GitHub API: MIT, 2,155 stars, pushed 2021-03-20)
123. https://github.com/Coldport/SpotMicroROS2 (GitHub API: MIT, pushed 2026-10-16)
124. https://spotmicroai.readthedocs.io ; https://spot-mini-mini.readthedocs.io/en/latest/source/spotmicro.html
125. PyPI: pin 4.1.0 (2026-07-08, aarch64), pin-pink 4.4.0, mink 1.3.0 (aarch64), placo 0.10.1 (aarch64), ikpy 4.1.0, kinpy 0.6.0, robot_descriptions 3.3.0, yourdfpy 0.0.60
126. https://pypi.org/project/fastapi/ (0.143.3, 2026-10-16)
127. https://pypi.org/project/fastapi-users/ (15.0.5, 2026-03-27) ; GitHub API: MIT, pushed 2026-08-17
128. https://www.tenable.com/plugins/cloud-security/436451 (GHSA-5j53-63w8-8625 / CVE-2025-68481)
129. https://pypi.org/project/authlib/ (1.9.1, 2026-10-14, BSD-3-Clause)
130. https://skycloak.io/blog/keycloak-vs-authentik-comparison/ ; https://use-apify.com/blog/authentik-vs-keycloak-2026
131. https://pypi.org/project/fastapi-keycloak-middleware/
132. https://opentelemetry.io/docs/languages/ (Python: traces stable, metrics stable, logs development)
133. https://pypi.org/project/opentelemetry-sdk/ (1.45.1, 2026-10-06) ; https://github.com/open-telemetry/opentelemetry-python
134. PyPI: prometheus-client 0.26.0 (2026-07-24), structlog 26.1.0 (2026-06-06)
135. https://pypi.org/project/pydantic-settings/ (2.16.0, 2026-10-14) ; https://packages.fedoraproject.org/pkgs/python-pydantic-settings/python3-pydantic-settings+yaml/fedora-rawhide.html
136. PyPI: hydra-core 1.3.7 (2026-09-14), omegaconf 2.4.0 (2026-10-09) ; https://newreleases.io/project/pypi/hydra-core/release/1.4.0rc1
137. https://pkg.go.dev/github.com/getsops/sops/v3 (v3.12.2, 2026-03-18) ; GitHub API: MPL-2.0, pushed 2026-10-13 ; https://main.getsops.io/docs/usage/identities/age/
138. PyPI: nicegui 3.18.0 (2026-10-07), reflex 0.10.0 (2026-10-08), streamlit 1.66.0 (2026-10-14)
139. https://talkpython.fm/episodes/show/525/nicegui-goes-3.0
140. https://pypi.org/project/pluggy/ (1.7.0, 2026-10-15) ; https://eli.thegreenplace.net/2026/plugins-case-study-pluggy/
141. https://cn.pycon.org/2026/en/talks/designing-plugin-systems-python-packages/
