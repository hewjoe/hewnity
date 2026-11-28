# 08. Open Questions for the Specification Session

> Direction update, 2026-11-09: the ROS 2 posture in question 10 is resolved by [HEW-ADR-0001](../docs/decisions/0001-ros2-first-integration.md): first-class compatibility and heavy early reuse, with MyRobotLab and custom capability integrations available. The remaining question is how to integrate them: plugins, programmatic mapping, a ROS-native application layer, or a combination. The historical defaults below do not override this direction; see the [current decision queue](../docs/planning/03-architecture-and-decisions.md).

Research session 1 of the MyRobotLab replacement project. Date: 2026-10-17.
These are the questions whose answers change the specification. Where a default is reasonable, it is stated so the spec session can proceed under that assumption if you do not answer. Questions are grouped; the ones marked **(blocking)** materially change the architecture.

## A. Hardware and zones

1. **(blocking) Controllers per zone today.** Which boards drive each of the four zones right now (Mega plus Nervo per side as InMoov defaults, or something else), on which ports, and does your wiring match the MRL default pin map in document 02 section 5 and document 03 section 1? Default assumption: two Megas with Nervo shields, left and right, wired per the defaults.
2. **(blocking) Appetite for hardware change.** Are you willing to (a) reflash the Megas with new firmware, (b) swap Megas for Teensy 4.1 on the Nervo footprint, (c) move some joints to feedback bus servos (Feetech STS3215 class), or (d) keep hardware exactly as is for now? Default assumption: (d) for phase 0 via a MrlComm bridge, (a) or (b) in phase 3, (c) for joints you upgrade anyway.
3. **Power domains.** How is each zone powered and switched today (XT60 per Nervo section, relays, manual switches)? Do you want the platform to switch zone power (via relay) or only to detect it?
4. **Current sensing.** Is there any per-rail current or voltage measurement in the robot now? If not, would you add INA219-class sensors per zone to support safe calibration on PWM servos?
5. **Brain host.** Which Pi (4 or 5, RAM), and is a Jetson or an x86 mini-PC an option for perception and local models? Will the brain live inside the robot or on a nearby machine?
6. **Operating system.** Raspberry Pi OS or Ubuntu Server on the Pi? This matters only if ROS 2 is adopted natively; the recommended path works on either.
7. **Cameras and Kinect.** Which eye cameras (USB or Pi camera, resolution), and which Kinect (v1 Xbox 360 or v2 Xbox One)? Is the Kinect essential, or would an OAK-D or other depth camera be acceptable if libfreenect proves painful?
8. **Spot Micro hardware.** What servos and controller does the Spot Micro use (PCA9685, bus servos), and what IMU? This fixes the second zone set and whether a gait plugin can share the motion service.
9. **Microphone and speakers.** Single mic, array (ReSpeaker), or a USB headset-class device? Where is audio output?

## B. Platform choices

10. **(blocking) ROS 2 posture.** Do you accept the recommendation of "custom Python core, ROS 2 as an optional peripheral via bridges", or do you want to go all-in on ROS 2 Jazzy and accept the colcon and OS coupling described in document 04?
11. **(blocking) Bus.** Zenoh (recommended), NATS, or MQTT? If you have a preference for a classic broker, say so now, since the key-space design depends on it.
12. **Rust now or later.** Do you want to write Rust in phase 1 (for example the servo bus driver or the MCU firmware host side), or keep everything Python until a measured need appears?
13. **Front end.** Python-only UI (NiceGUI plus viser, fastest) or a React/Vite front end (more work, better long-term product)? Do you expect anyone other than you to use the UI?
14. **Deployment shape.** One daemon on the Pi plus optional zone nodes, or containers (Docker Compose) from the start? Is a laptop or Mac always available for the simulator and heavy perception?
15. **Project name and repo layout.** New repo (recommended) or inside one of the existing three? Monorepo with workspace packages is the recommendation.
16. **License.** Apache-2.0 or MIT for the platform? Note that InMoov meshes are CC BY-NC and the Lucy-Robotics URDF is GPL-3.0; the platform should not vendor them.

## C. Intelligence and interaction

17. **(blocking) Cloud or local models.** Is it acceptable for conversation to use a cloud model (Claude, OpenAI, Gemini) with a local model (Ollama) as offline fallback, or must everything run locally? This sets latency expectations and the Pi versus Jetson question.
18. **Which agent runtime.** Do you want to standardise on one provider's agent SDK, or keep the agent loop provider-agnostic (MCP tools plus a thin loop)? Default: provider-agnostic, MCP-first.
19. **Voice.** Push-to-talk, wake word, or always listening with VAD? Which languages (MRL supports 13 locales; which do you actually use)?
20. **Safety policy for LLM-driven motion.** Which tools may the agent call without confirmation (look, speak, small head motion), which require sim pre-flight, and which require a human confirmation (full-arm gestures, anything near people)? Should there be a physical or UI e-stop that the agent cannot override?
21. **Chatbot continuity.** Do you want to keep the AIML personality bots (ProgramAB) as a fallback or scripted layer, or replace them entirely with an LLM persona plus tools?
22. **Memory.** Should the agent remember people, preferences and past conversations across sessions? Where should that live (local store, encrypted)?

## D. Calibration and motion

23. **Calibration UX.** Describe the ideal flow for calibrating a finger and a shoulder. Hand-move with torque off (needs feedback servos), guided slider with incremental stepping and a "mark limit" button, or automatic with current sensing?
24. **Per-joint safety data.** Do you have known-safe ranges from your MRL config sets (`data/config/<set>/i01.*.yml`)? If so, they should be imported as the starting calibration. Are those files available?
25. **Gesture library.** Do you want all 223 InMoov2 gestures ported, a curated subset, or only the API shim with your own gestures?
26. **Motion quality bar.** Is 50 to 100 Hz position control sufficient (hobby servos), or do you foresee needing torque or impedance control that would justify the Rust spine early?

## E. Observability, security, operations

27. **Collector.** Do you already run Grafana, Prometheus, Loki, an OpenTelemetry collector, or a cloud observability service? If not, is a second host (NAS, mini-PC) available to run them?
28. **Identity provider.** For the OAuth option: Google, GitHub, Auth0, or a self-hosted Authentik? Who besides you needs accounts?
29. **Network exposure.** Will the robot ever be reachable from outside your LAN (remote telepresence)? This decides whether TLS and OIDC are phase 1 or phase 3.
30. **Data retention.** How much MCAP recording do you want by default (last N minutes ring buffer, every session, only on request)?

## F. Process

31. **Scope of the spec session.** One specification covering the platform, or separate specs for platform core, MCU protocol, calibration, and intelligence? Recommendation: one architecture spec plus per-subsystem specs written in the order of the phases in document 07.
32. **Validation hardware for phase 0.** Which zone will be the first on the new platform? Recommendation: the head (fewest servos, most sensors, most visible result).
33. **Community intent.** Is this a personal platform, or do you want it usable by other InMoov builders? The answer changes how much effort goes into docs, installers and the compatibility shim.

## G. Raised by the intelligence and calibration research (document 06)

34. **Licensing posture.** Are GPL (Piper TTS, the Lucy-Robotics InMoov URDF), AGPL (Ultralytics YOLO26) and CC BY-NC (openWakeWord models, InMoov meshes) acceptable inside the platform, or must they stay as optional plugins behind process boundaries? This depends on your answer to question 16.
35. **URDF ownership.** Adopt the Lucy-Robotics xacro as is, fork Artur Fedjukevits' `inmoov_description` (SRDF self-collision pairs, estimated inertias), or measure your own robot and regenerate? Who maintains the Spot Micro URDF?
36. **Accelerators.** Pi 5 only, Pi 5 plus a Hailo AI HAT for detection and pose, a Jetson Orin Nano Super for VLM and pose, or a LAN x86 GPU box as the "cortex" with the robot as a thin client?
37. **Offline policy.** Exactly what must work with no network: wake word, safety, basic gestures and status answers are the recommended minimum. Is a 2.5 to 5 second local conversational turn acceptable as the degraded mode?
38. **Voice protocol standard.** OpenAI Realtime protocol (cloud and Hugging Face speech-to-speech interchangeable), Wyoming or ESPHome (Home Assistant ecosystem), or plain Pipecat processors? Recommendation: Realtime protocol at the brain boundary, Pipecat inside.
39. **Which joints get feedback first.** If bus servos are adopted gradually, the highest tendon risk is fingers, wrist and jaw; shoulders need the higher-torque class. Agree the order.
40. **Recording privacy.** MCAP recordings will contain household audio and video. Record every session, a ring buffer, or on demand only? Where is it stored and for how long?
41. **Automatic torque-off thresholds.** Which signals (rail current, servo load, temperature, position error) trigger an automatic torque-off versus only an alert, and per zone or per joint?
42. **Wake word vendor.** openWakeWord (free, models CC BY-NC-SA, custom words trained in Colab) or Porcupine (free-tier status unclear as of October 2026)? Recommendation: openWakeWord unless its license is a problem.
