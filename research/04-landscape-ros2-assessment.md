# 04. Landscape: ROS 2 as the Platform (or as a Peripheral)

> Direction update, 2026-11-09: this is historical research. Its recommendation to make ROS 2 an optional peripheral is superseded by [HEW-ADR-0001](../docs/decisions/0001-ros2-first-integration.md): ROS 2 is a first-class integration used heavily from the beginning. Integration mechanisms remain open for research; retain the assessments below as dated inputs, not current project policy.

Research session 1 of the MyRobotLab replacement project. Date: 2026-10-17.
This document assesses ROS 2 against the stated requirements. Every date and version claim in the detailed report was checked against primary sources on 2026-10-17 (ROS 2 release tables, REP 2000, OSRF Discourse, GitHub, ROS Index, gazebosim.org, foxglove.dev); the agent flagged two gaps inline (REP 2000 had no Lyrical section yet; no Pi boot-time benchmark exists).

## Key takeaways

1. **Distros, October 2026.** Lyrical Luth (released 2026-05-22, LTS to May 2031, Ubuntu 26.04 Tier 1, Python 3.14); Kilted Kaiju (EOL December 2026); Jazzy Jalisco (LTS to May 2029, Ubuntu 24.04, Python 3.12); Humble to May 2027. Jazzy is the pragmatic Pi target today; Lyrical means reimaging to Ubuntu 26.04 and the ecosystem (micro-ROS, Isaac Sim, Webots, O3DE) had not caught up when checked.
2. **Fast DDS is still the default middleware.** `rmw_zenoh_cpp` is Tier 1 since Kilted but opt-in, still needs a router process, and cannot interoperate with `zenoh-bridge-ros2dds` or with non-rcl Zenoh clients. If you bridge a Zenoh-based custom platform to ROS 2, leave the ROS side on Fast DDS.
3. **Raspberry Pi reality.** Tier 1 means Ubuntu Server arm64. Raspberry Pi OS is Tier 3 and depends on one-person deb repos ("rospian"); Docker is the official escape hatch; RoboStack/pixi is the route on macOS. One TurtleBot 4 datapoint: about 20% CPU and 1 GB RAM for a full nav stack on a Pi 5.
4. **Python packaging is the hidden tax.** colcon/ament even for pure Python, `ament_cmake` for any custom message, a venv with `--system-site-packages`, `numpy<2` pin for apt-built `cv_bridge`, and an unresolved shebang bug for `ros2 run` with uv. A February 2026 "Letting Python Be Python" thread produced no decision. Lyrical's `rclpy.AsyncNode` is the first first-class asyncio pattern and cuts CPU versus the default executor.
5. **Microcontrollers.** rosserial is dead. micro-ROS supports Teensy 4.1 (USB serial, Ethernet), ESP32 (Wi-Fi UDP), Pico; Lyrical not yet listed. Its memory pools are static and sized at build time, so "attach a servo at runtime" becomes "design array-shaped topics once". A plain framed serial protocol plus a rclpy bridge node is a normal, accepted pattern.
6. **The model side is where ROS 2 shines for this project.** URDF plus `robot_state_publisher` plus tf2 answers "where are the extremities" out of the box; Gazebo pairs per LTS (Jazzy-Harmonic, Lyrical-Jetty); `mujoco_ros2_control` exists; rosbag2 records MCAP by default; Foxglove's free tier covers hobbyists. A community InMoov URDF with ros2_control and gz-sim already exists (Sentience-Robotics/inmoov_urdf, GPL code, CC BY-NC meshes), as does a Jazzy Spot Micro stack with its own IK and servo calibration (Coldport/SpotMicroROS2).
7. **The platform side is DIY in ROS 2.** No web UI beyond rosbridge/roslibjs, no REST, no users or OAuth (rosbridge has TLS and topic whitelists only), no metrics exporter, no config editor, no device registry. These are exactly the "robot management platform" features requested.
8. **ros2_control is overkill for position-only hobby servos** unless you want sim parity through `gz_ros2_control`; hardware interfaces must be C++. The only hobby drivers are PCA9685 (proof of concept), Feetech and Dynamixel. MoveIt 2 is the heavy IK option and is worst on under-actuated low-accuracy arms like InMoov's; Pinocchio, ikpy or pykin over the same URDF is the right size.
9. **LLM integration already exists in the ROS 2 world.** `ros-mcp-server` (Apache-2.0, talks through rosbridge) lets Claude or other MCP clients drive any graph with no robot code changes; RAI (Robotec.ai) is the closest thing to "chatbot agents with physical presence"; ROSA (NASA JPL) is inspiration with thin maintenance. Because `ros-mcp-server` sits on the rosbridge protocol, a non-ROS platform that speaks rosbridge gets it for free.
10. **Candid verdict.** All-in ROS 2 trades Java's weight for colcon's. The best fit is a Python core that owns config, calibration, UI, auth, observability and the agent, and reaches ROS 2 through maintained bridges: speak the rosbridge protocol natively, run one rclpy adapter on the laptop for `robot_state_publisher`, RViz, Gazebo and MoveIt, use `zenoh-bridge-ros2dds` (1.10.1, 2026-09) for WAN links, and write MCAP with the MIT Foxglove SDK without any ROS dependency.

---

# Detailed report (agent-produced, URL-cited)

# ROS 2 as a MyRobotLab replacement for InMoov + Spot Micro: an evidence-based assessment (Oct 2026)

Scope: a Python-first hobbyist/pro replacing MyRobotLab (Java) for an InMoov humanoid (hobby servos on Arduino Mega "Nervo" boards via MrlComm, eye cameras, Kinect v1, ultrasonics, mic) and a Spot Micro quadruped. Brain on Raspberry Pi 4/5 and other Python hosts; Teensy-class MCUs for low-level I/O. Everything version- or date-sensitive below was checked against a primary source on 2026-10-17; where I could not confirm something, I say so.

---

## 1. ROS 2 state of the world, October 2026

**Active distributions (official table, `ros2/ros2_documentation` Releases.rst):**

| Distro | Released | EOL | Notes |
|---|---|---|---|
| Lyrical Luth | 2026-05-22 | May 2031 | LTS; Ubuntu 26.04 Tier 1 |
| Kilted Kaiju | 2025-05-23 | **December 2026** | short-lived; Ubuntu 24.04 |
| Jazzy Jalisco | 2024-05-23 | May 2029 | LTS; Ubuntu 24.04 |
| Humble Hawksbill | 2022-05-23 | May 2027 | LTS; Ubuntu 22.04 |
| Makoa Mata-mata | May 2027 (planned) | Dec 2028 | next, non-LTS |
| Rolling Ridley | continuous | - | dev distro |

Source: https://raw.githubusercontent.com/ros2/ros2_documentation/rolling/source/Releases.rst. Note that some third-party blogs say Kilted EOL is "November 2026"; the official table says December 2026.

**Platforms and Python.** Lyrical Tier 1 is Ubuntu 26.04 (amd64, arm64) and Windows 11; Tier 2 RHEL 10; Tier 3 Ubuntu 24.04, macOS, Debian Trixie, OpenEmbedded (release announcement: https://discourse.openrobotics.org/t/ros-2-lyrical-luth-released/55021). Jazzy and Kilted are Tier 1 on Ubuntu 24.04 amd64/arm64; REP 2000 lists minimum Python 3.8 (Jazzy) and 3.9 (Kilted), but in practice you get the distro interpreter: Ubuntu 24.04 ships Python 3.12.3 (Kilted release notes: https://raw.githubusercontent.com/ros2/ros2_documentation/rolling/source/Releases/Release-Kilted-Kaiju.rst; REP 2000: https://raw.githubusercontent.com/ros-infrastructure/rep/master/rep-2000.rst). Ubuntu 26.04 ships Python 3.14 as default (Ubuntu transition tracker: https://transitions.ubuntu.com/html/python3.14-default.html). Caveat: the REP 2000 text I fetched did not yet contain a Lyrical section, so the Lyrical Python floor is inferred from its Tier 1 OS.

**Middleware / rmw_zenoh.** `rmw_zenoh_cpp` became Tier 1 in Kilted ("The rmw_zenoh_cpp is now considered Tier 1", Kilted release notes above; the Tier-1 tracking issue was closed completed on 2025-04-16: https://github.com/ros2/rmw_zenoh/issues/265). It is **not** the default anywhere: Fast DDS "will continue serving as the default middleware implementation for ROS 2" for Lyrical (eProsima post, 2026-05-25: https://discourse.openrobotics.org/t/ros-2-lyrical-luth-and-11-years-of-fast-dds-as-ros-2-default-middleware/55062). You opt in with `RMW_IMPLEMENTATION=rmw_zenoh_cpp`, you still need to launch a Zenoh router (README: "Manually launching Zenoh router won't be necessary in the future"), it "cannot interoperate with zenoh-plugin-ros2dds", and interop with non-rcl Zenoh clients is "beyond the scope" of the project (https://github.com/ros2/rmw_zenoh/blob/rolling/README.md). That last point matters for the hybrid option in section 10.

**What Lyrical changed that a hobbyist will notice** (release notes: https://raw.githubusercontent.com/ros2/ros2_documentation/rolling/source/Releases/Release-Lyrical-Luth.rst):
- `rclpy.AsyncNode`: run an asyncio loop alongside rclpy and `await` service calls; "uses significantly less CPU compared to the default SingleThreadedExecutor". This is the first time Python-native async is a first-class pattern, which is directly relevant to a Python-first design.
- Parameter YAML files accept explicit type tags (`!!int`, `!!float`, ...) so ambiguous values stop being misparsed.
- `rosbag2` control from Python and over services, circular recording.
- URDF 1.2: quaternions, capsules, acceleration/jerk limits.
- Gazebo Jetty is the paired simulator (`ros-lyrical-ros-gz`).
- The catch: Lyrical requires Ubuntu 26.04 as Tier 1. If your Pi runs Ubuntu 24.04 today, Jazzy (EOL 2029) is the pragmatic LTS; Lyrical means reimaging to 26.04 (Ubuntu does publish 26.04 Pi images: https://ubuntu.com/download/raspberry-pi).

## 2. Running ROS 2 on a Raspberry Pi 4/5

**Official stance.** The ROS 2 Pi how-to says 64-bit Ubuntu on arm64 is Tier 1, arm32 is Tier 3, and "Raspberry Pi OS is Debian-based (Tier 3), but it can run Ubuntu Docker containers to get Tier 1 support" (https://raw.githubusercontent.com/ros2/ros2_documentation/jazzy/source/How-To-Guides/Installing-on-Raspberry-Pi.rst). Practical read: run Ubuntu Server 24.04 (Jazzy) or 26.04 (Lyrical) and `apt install ros-<distro>-ros-base`. Everything else is a workaround.

**Raspberry Pi OS (Debian Trixie).** Two community efforts exist: "rospian" publishes signed, rosdep-compatible Jazzy debs for Pi OS Trixie arm64 (announced 2026-01-21; the author says the official ROS apt repo has "too many dependency issues" on Trixie, and the packages are self-tested only: https://discourse.openrobotics.org/t/native-ros-2-jazzy-debian-packages-for-raspberry-pi-os-debian-trixie-arm64/51965, https://github.com/rospian/rospian-repo), and Ar-Ray-code ships a `ros-lyrical-desktop` arm64 deb for Trixie (https://github.com/Ar-Ray-code/rpi-bullseye-ros2). Neither is official.

**RoboStack / pixi.** RoboStack now recommends Pixi, offers humble/jazzy/kilted/lyrical/rolling channels, and lists `linux-aarch64` and `osx-arm64` among platforms. It warns not to mix a RoboStack env with an apt ROS install because of `PYTHONPATH` conflicts (https://robostack.github.io/GettingStarted.html). This is the realistic path for a ROS 2 toolchain on your Mac for simulation/MoveIt work; I could not find evidence that every Jazzy package is built for aarch64, and one project note reported Gazebo being weaker under RoboStack than native (https://github.com/C-O-R-A/.github/issues/42). Treat RoboStack-on-Pi as "possible, not the beaten path".

**Docker.** Official `ros:<distro>-ros-core|ros-base|perception` images exist and Docker pulls the arm64 variant automatically on a Pi (https://www.hackster.io/nilutpolkashyap/running-ros-2-with-docker-on-raspberry-pi-d7d079). Hardware access (I2C, serial, cameras) needs `--device`/`--privileged` and `--net=host` for DDS discovery; the micro-ROS agent's own docs use exactly `-v /dev:/dev --privileged --net=host` (https://github.com/micro-ROS/micro_ros_arduino).

**Overhead.** No idle benchmark exists in the sources. The best datapoint: a TurtleBot 4 stack (lidar, OAK-D, Nav2-class nodes) on a Pi 5 with Jazzy reported "load 0.8 (20% CPU), mem 1G of 7.75G" (https://github.com/turtlebot/turtlebot4/discussions/517). A real-time-patched Pi image for Jazzy/24.04 exists with "exceptional" scheduling latency, no figures published (https://discourse.openrobotics.org/t/real-time-raspberry-pi-ros-2-image-updated-for-jazzy-and-24-04/45047). Boot time: no measured figures found anywhere; measure with `systemd-analyze`.

**rclpy-only development.** Pure-Python nodes are practical and common. Two known taxes: (1) rclpy's default `SingleThreadedExecutor` burns noticeably more CPU than the new Lyrical `AsyncNode` and Kilted's "experimental events executor" (Kilted/Lyrical notes above), which matters on a Pi with dozens of small nodes; (2) hardware-interface plugins for ros2_control and composable components must be C++ (see sections 4 and 9).

**Python packaging friction (this is the big one for you).**
- Official guidance is still a plain venv inside the colcon workspace with a `COLCON_IGNORE` marker, and a warning that conda interpreters mismatch the system binaries (https://docs.ros.org/en/rolling/How-To-Guides/Using-Python-Packages.html).
- A Feb 2026 thread, "Letting Python Be Python", argues "python is neutered, not allowed to use its own tools and style"; the Pixi maintainer explains the root cause: "a ROS package is actually a Ament package, and that's what makes it hard to mix with pypi". No OSRF decision followed (https://discourse.openrobotics.org/t/letting-python-be-python-should-ros-2-be-less-strict-with-the-python-ecosystem-notably-pip-conda-venv/52385).
- An Aug 2, 2026 field report on **uv** with apt-installed Jazzy documents five failure modes; the one with no complete workaround is that `ros2 run` executes ament_python console scripts with the system interpreter (setuptools bakes the shebang; ros2/ros2#1094). Working recipe: `uv venv --system-site-packages` from `/usr/bin/python3`, `python-preference = "only-system"`, pin `numpy<2` because apt-built `cv_bridge` expects the numpy 1.x ABI, source ROS then activate the venv, and build with `.venv/bin/python -m colcon build` if you need `--symlink-install` (https://discourse.openrobotics.org/t/uv-on-ros-2-a-field-report-on-workspace-level-virtual-environments-five-failure-modes-and-minimal-colcon-ament-proposals/57111). A community `colcon-uv` extension exists (https://github.com/nzlz/colcon-uv).
- Net: you can keep `pyproject.toml`/uv, but you will carry a page of glue and you will build Python with colcon, not `uv build`.

## 3. Microcontroller story

**rosserial is ROS 1 only.** micro-ROS's own comparison page says rosserial "is meant to work with ROS 1"; micro-ROS on Micro XRCE-DDS is the official replacement (https://micro.ros.org/docs/overview/comparison). No ROS 2 rosserial exists.

**micro-ROS on Teensy 4.x.**
- `micro_ros_arduino` lists Teensy 4.1 as "Supported" (Teensyduino 1.58.x), Teensy 4.0 as "Not tested", and states "Only USB serial transports are provided". Its active branch/Docker tag is `kilted`; PlatformIO support was "deprecated in favor of its own build system: micro_ros_platformio" (https://github.com/micro-ROS/micro_ros_arduino).
- `micro_ros_platformio` (the current toolchain): Teensy 4.1 serial + native_ethernet, Teensy 4.0 serial, ESP32 serial/wifi/ethernet(community), Pico/Pico 2 serial; distros humble/jazzy/kilted(default)/rolling. **Lyrical is not listed** (https://github.com/micro-ROS/micro_ros_platformio).
- Memory: Teensy 4.1 has 1024K RAM and 8 MB flash at 600 MHz (https://www.pjrc.com/store/teensy41.html), so the default `colcon.meta` profile fits with room to spare.
- Host side: `docker run ... microros/micro-ros-agent:kilted serial --dev /dev/ttyACM0` (micro_ros_arduino README). If the agent is not running, the MCU simply does not exist on the graph.

**How dynamic is it?** Not very, by design. `rmw_microxrcedds` uses static per-entity memory pools sized at build time (`RMW_UXRCE_MAX_PUBLISHERS` default 4, etc., set in `colcon.meta`); Vulcanexus docs: bounded dynamic memory during entity creation and "zero dynamic memory at runtime" (https://github.com/micro-ROS/rmw_microxrcedds, https://docs.vulcanexus.org/en/iron/rst/tutorials/micro/memory_management/memory_management.html). Practical consequence: you cannot "add a servo as a new topic" at runtime; you design firmware topics as arrays (e.g., a `JointState`-style command of N channels, a sensor array topic) so that attaching a servo is a host-side config change, not a reflash. A parameter server exists in micro-ROS for calibration-style values but costs extra pool slots (https://micro.ros.org/docs/tutorials/programming_rcl_rclc/parameters/).

**ESP32 and RP2040.** `micro_ros_espidf_component` has humble/jazzy/kilted/rolling branches, tested on ESP-IDF 5.4-6.0 with ESP32/S2/S3/C3/C6; UDP-over-WiFi is the default transport, UART optional (https://github.com/micro-ROS/micro_ros_espidf_component). `micro_ros_raspberrypi_pico_sdk` is on `kilted`, USB serial by default, UART via CMake; Pico W WiFi and RP2350 are not mentioned (https://github.com/micro-ROS/micro_ros_raspberrypi_pico_sdk). Community Pico W WiFi forks exist (https://github.com/NITKK-ROS-Team/micro_ros_raspberrypi_pico_sdk).

**Plain serial + bridge node.** This remains the common hobbyist route: a pyserial-based rclpy node that speaks your own framed protocol (e.g., keep MrlComm as-is on the Nervo boards and write one Python bridge). Evidence that it is normal rather than frowned upon: the partial ROS 2 port of `ros_arduino_bridge` (https://github.com/benbongalon/ros_arduino_bridge), community Q&A confirming pyserial inside ROS 2 nodes (https://answers.ros.org/question/364894/ros2-serial-communication-with-arduino), and simple Arduino/rclpy demos (https://github.com/anasderkaoui/ROS2-and-Arduino-serial-communication). You own framing, checksums and timing; in exchange you avoid the agent process, the static-memory tuning and the per-distro firmware rebuild.

## 4. Servo / hobby-robot building blocks

**ros2_control.** The Jazzy "supported robots" page lists exactly three hobby-relevant hardware interfaces: Feetech servos, a PCA9685 16-channel PWM/servo driver (https://github.com/rosblox/pca9685_ros2_control), and ROBOTIS Dynamixel (https://control.ros.org/jazzy/doc/supported_robots/supported_robots.html). The PCA9685 repo is small (37 commits, 27 stars, no releases, no license shown, no distro stated) and its author called it proof-of-concept in 2023 (https://discourse.openrobotics.org/t/ros2-control-hardware-interface-for-adafruit-16-channel-pwm-servo-bonnet-for-raspberry-pi-pca9685/31772). There is no Arduino/MrlComm-style interface. Hardware components are C++ pluginlib classes (https://control.ros.org/jazzy/doc/ros2_control/hardware_interface/doc/writing_new_hardware_component.html), so if you adopt ros2_control you write C++ for the one layer closest to your servos, or you skip ros2_control and publish `JointState` yourself. For 20-40 position-only hobby servos with no feedback, ros2_control is overkill unless you want `joint_trajectory_controller` and Gazebo/MuJoCo parity "for free" via `gz_ros2_control`/`mujoco_ros2_control`; that parity is the main reason to pay for it.

**FK: URDF + robot_state_publisher + TF2.** This is the part of ROS 2 that most directly answers your "estimate extremity positions in 3D" requirement and it is mature: `robot_state_publisher` consumes a URDF and `/joint_states` and broadcasts TF frames; `joint_state_publisher(_gui)` fakes joint states for testing (https://docs.ros.org/en/jazzy/Tutorials/Intermediate/URDF/Using-URDF-with-Robot-State-Publisher.html). Query any frame-to-frame transform with tf2 (https://docs.ros.org/en/jazzy/Tutorials/Intermediate/Tf2/Tf2-Main.html). Lyrical's URDF 1.2 adds jerk/acceleration limits for new files only.

**IK.**
- **MoveIt 2** has binaries for Jazzy and Kilted on 24.04 and Lyrical on 26.04 and recommends CycloneDDS (https://moveit.ai/install-moveit2/binary/). Python API is `moveit_py` (https://github.com/moveit/moveit2). Jazzy releases lag: last Jazzy release was Dec 2025 and a Sept 2026 issue is asking for a new one (https://github.com/moveit/moveit2/issues/3887). A very recent (2026-10-02) write-up of configuring a 3-joint hobby arm on Jazzy lists the pain: YAML type errors crashing `move_group`, action namespace mapping, start-state deviation aborts, and the default KDL solver failing on under-actuated arms until `position_only_ik: true` (https://discourse.openrobotics.org/t/moveit-2-setup-assistant-tutorial-custom-3-joint-arm-troubleshooting-guide-ros-2-jazzy/58541). An InMoov arm (roughly 5 DOF without wrist roll fidelity) is exactly the under-actuated, low-accuracy case MoveIt is worst at; its collision-aware planning is the one thing you would really gain.
- **Lighter IK:** Pinocchio 4.1.0 is packaged for jazzy/kilted/lyrical/rolling (https://index.ros.org/p/pinocchio/) and runs from a URDF in Python with or without ROS. ikpy (https://ikpy.readthedocs.io/en/stable/chain.html) and pykin (https://pypi.org/project/pykin/) are pure-Python URDF IK libraries that need no ROS at all. For "put the hand roughly here", a numeric IK over the same URDF you feed to `robot_state_publisher` is the right size.

## 5. Simulation

**Gazebo pairing (official table, https://gazebosim.org/docs/latest/ros_installation/):** Humble->Fortress, Jazzy->Harmonic, Kilted->Ionic, Lyrical/Rolling->Jetty, all via `ros-<distro>-ros-gz` vendor packages; off-pairings need `packages.osrfoundation.org` binaries or a source build of `ros_gz`. Jetty is LTS, "Supported Sep, 2025 to May, 2031", and Gazebo is moving to March releases named to match the ROS distro (the 2027 one starts with "M"). Jetty adds Zenoh as an optional transport.

**Laptop vs Pi.** Gazebo's binary install page only targets Ubuntu 24.04 and does not state architectures (https://gazebosim.org/docs/jetty/install_ubuntu/); I found no benchmark of Gazebo Harmonic/Jetty on a Pi 5 and no official confirmation that `gz-sim-vendor` ships arm64 binaries, though the rospian author reports Gazebo plugins loading on Pi OS. Plan on simulation living on the laptop (headless mode runs 5-10x real time on a desktop vs 1x with GUI in one project's numbers: https://sarcam.readthedocs.io/dev/simulation.html) and the Pi only ever running the real-hardware graph. On your Mac, RoboStack's `osx-arm64` channel is the only non-VM route and its Gazebo support is reportedly weaker.

**Alternatives bridged to ROS 2.**
- `mujoco_ros2_control` (ros-controls): supports Humble/Jazzy/Kilted/Lyrical/Rolling and is apt-installable on Rolling; it needs ros2_control (https://github.com/ros-controls/mujoco_ros2_control, https://control.ros.org/jazzy/doc/mujoco_ros2_control/doc/index.html).
- `webots_ros2`: Jazzy packages exist (https://docs.ros.org/en/jazzy/p/webots_ros2/); I could not confirm Kilted/Lyrical releases from the repo page (https://github.com/cyberbotics/webots_ros2).
- Isaac Sim 5.1: "compatible with ROS 2 Humble and ROS 2 Jazzy" only; NVIDIA staff say they support LTS distros only (https://docs.isaacsim.omniverse.nvidia.com/5.1.0/installation/install_ros.html, https://forums.developer.nvidia.com/t/ros2-kilted-support-for-isaacsim-6-0-5-1/357516). Needs an RTX GPU.
- O3DE ROS 2 Gem: tested with Humble and Jazzy, not available on Windows (https://docs.o3de.org/docs/user-guide/gems/reference/robotics/ros2/).

**Existing InMoov models.** Yes: `Sentience-Robotics/inmoov_urdf` is a Jazzy/24.04 xacro + ~290 Collada meshes + ros2_control (mock and real hardware modes) + gz-sim launch set; code GPL-3.0, meshes CC BY-NC 4.0, 3 stars, CI and pytest present (https://github.com/Sentience-Robotics/inmoov_urdf). Their older `inmoov_ros_sim` (Humble/Fortress) was archived 2026-05-23 (https://github.com/Sentience-Robotics/inmoov_ros_sim). `Artur-Fedjukevits/inmoov_ros2` is a Jazzy stack for a physical InMoov derived from that description (https://github.com/Artur-Fedjukevits/inmoov_ros2). The legacy `MyRobotLab/inmoov_ros` is ROS 1 and hard-coded to one robot (https://github.com/MyRobotLab/inmoov_ros). Expect to re-measure joint origins against your own build; the licenses (GPL + NC meshes) matter if you ever ship anything.

**Spot Micro.** `mike4192/spotMicro` is ROS 1 Kinetic on a Pi 3B; its xacro is RViz-only (https://github.com/mike4192/spotMicro). I could not find a repo literally named `spot_micro_ros2`. Closest ROS 2 work: `Coldport/SpotMicroROS2` (Jazzy, Pi 5, PCA9685, BNO055, RPLidar, own `spot_micro_ik` library with servo calibration, MIT, no Gazebo, 1 star: https://github.com/Coldport/SpotMicroROS2). The CHAMP quadruped controller has a ROS 2 port and a Jazzy + Gazebo Harmonic Unitree Go2 config you could re-parameterise for Spot Micro geometry (https://github.com/khaledgabr77/unitree_go2_ros2, https://gitee.com/qlmp/champ). A Spot Micro URDF+Gazebo under ROS 2 is assembly work, not a download.

## 6. Web UI, REST, CLI

- **rosbridge_suite** is maintained and released for every current distro: humble 2.0.8, jazzy 2.7.1, kilted 3.3.1, lyrical/rolling 4.2.1, all updated 2026-10-05 (https://index.ros.org/r/rosbridge_suite/). `ros2-web-bridge` is explicitly unmaintained (https://github.com/RobotWebTools/ros2-web-bridge). roslibjs on top of rosbridge is still the "build a dashboard" default.
- **foxglove_bridge** now lives in the MIT-licensed `foxglove-sdk` (Rust core, Python/C++ bindings, MCAP writer) and is released at 3.6.1 for humble through lyrical as of 2026-10-13 (https://github.com/foxglove/foxglove-sdk, https://index.ros.org/p/foxglove_bridge/). It is the faster live-viz transport.
- **Foxglove the app.** The open-source Studio edition was discontinued in March 2024 ("our future development will be closed source"); the last 1.x stays public under MPL-2.0 (https://discourse.openrobotics.org/t/foxglove-2-0-integrated-ui-new-pricing-and-open-source-changes/36583, https://github.com/AD-EYE/foxglove-opensource). The current pricing page lists a $0 Free plan, "Perfect for individuals and hobbyists", "available to everyone and will remain free forever", with 3 users, 5 devices, 10 GB cloud storage, 1 project (https://foxglove.dev/pricing). The desktop app requires a sign-in on first launch, then works offline. MCAP is Apache-2.0 and is the rosbag2 default (section 7). For a personal robot this is free and excellent; it is not self-hostable and it is not your product UI.
- **Vizanti** is a browser-native 2D visualiser/mission planner built on rosbridge with Humble/Jazzy support (https://discourse.openrobotics.org/t/vizanti-mission-planner-jazzy-release-rws-other-news/40333).
- **REST.** There is no standard REST gateway for ROS 2. The pattern people actually use is a small FastAPI/Flask service that embeds rclpy (or talks to rosbridge) and exposes HTTP + auth, with rosbridge/foxglove_bridge for live streams (https://skillshub.wtf/arpitg1304/robotics-agent-skills/ros2-web-integration). You would build this yourself either way.
- **CLI.** `ros2 topic|service|action|param|bag|doctor` is comprehensive; Lyrical added multi-node `param get`, `topic bw --all`, `service info --verbose` (release notes above). `ros2ai` adds `ros2 ai query|exec` backed by OpenAI or Ollama, with an apt package on Kilted (https://github.com/fujitatomoya/ros2ai).

## 7. Security and observability

- **SROS2 / DDS-Security** provides authentication, access control and encryption of the DDS graph; it is off by default and has been tested against Fast DDS, Cyclone and Connext (https://github.com/ros2/sros2/tree/jazzy, https://design.ros2.org/articles/ros2_dds_security.html). rmw_zenoh marked SROS2-style security as done on its Tier-1 checklist (issue #265 above). This protects node-to-node traffic on your LAN; it does nothing for a browser.
- **Web auth: none built in.** rosbridge exposes `ssl`/`certfile`/`keyfile` and `topics_glob`/`services_glob`/`params_glob` whitelists (https://index.ros.org/p/rosbridge_server/) but no users, roles or OAuth; the historical `rosauth` token scheme is ROS 1-era and I could not confirm a maintained ROS 2 port (https://answers.ros.org/question/280795/rosbridge-authentication-and-user-roles/). Basic auth + OAuth therefore means your own gateway (FastAPI + a reverse proxy such as oauth2-proxy) in front of rosbridge. Same work as in a custom platform.
- **Logging.** Console (stderr), `~/.ros/log` via `rcl_logging_spdlog`, and the `/rosout` topic; configured with `ROS_LOG_DIR`, `ROS_HOME`, `RCUTILS_LOGGING_*`, `RCUTILS_CONSOLE_OUTPUT_FORMAT`. No forwarding to Loki/Elastic/etc. is built in; you ship files or subscribe to `/rosout` (https://docs.vulcanexus.org/en/jazzy/ros2_documentation/source/Concepts/Intermediate/About-Logging.html).
- **Tracing.** `ros2_tracing` is LTTng-only and Linux-only, currently 8.2.6 (https://github.com/ros2/ros2_tracing, https://index.ros.org/r/ros2_tracing/). Excellent for executor latency work; not an app-metrics system.
- **Metrics.** No first-party Prometheus/OpenTelemetry exporter. Community: `ros-opentelemetry` adds OTel traces/logs/metrics to C++ and Python nodes (https://discourse.openrobotics.org/t/ros2-x-opentelemetry-end-to-end-telemetry-for-robotics/50658); `ros2_pulse` is an LD_PRELOAD topic-rate probe with JSONL output for Prometheus/OTel sidecars, CI-tested on Humble/Jazzy/Kilted (https://github.com/TanayK07/ros2_pulse). Since your nodes are Python, the plain `opentelemetry-sdk` inside your own nodes is the least-friction route.
- **Recording.** rosbag2's default storage is MCAP ("The default is mcap": https://raw.githubusercontent.com/ros2/rosbag2/rolling/README.md), readable by Foxglove and the Python `mcap` libs. Lyrical adds start/stop/seek from Python and over services. This is a genuine out-of-the-box win: free, structured, replayable flight recorder for every sensor and command.

## 8. AI / LLM integration

- **NASA JPL ROSA**: LangChain-based agent for ROS 1 and ROS 2, `pip3 install jpl-rosa`, Python 3.9+, Apache-2.0, subclass `ROSA` to add tools; 1.7k stars but only 71 commits and no visible release cadence (https://github.com/nasa-jpl/rosa). Good inspiration, thin maintenance.
- **ros-mcp-server**: an MCP server that talks to the graph through rosbridge, so an LLM client (Claude Code, Claude Desktop, Cursor, Gemini CLI listed) can list/publish/subscribe topics, call services and set params on Jazzy/Humble/others with "no changes to existing robot source code"; Apache-2.0, Python 3.10+, ~1.5k stars, 400+ commits; action support is still listed as needing work (https://github.com/robotmcp/ros-mcp-server). This is the fastest path from "ROS 2 robot" to "Claude can drive it", and because it sits on rosbridge it works equally well against a non-ROS system that implements the rosbridge protocol.
- **RAI (Robotec.ai)**: a vendor-agnostic agent framework with ROS 2 connectors (topics/services/actions as tools), `rai_asr` and `rai_tts` packages, Humble/Jazzy, Python 3.10/3.12, Apache-2.0 (https://github.com/RobotecAI/rai). Closest thing to "chatbot agents with physical presence" that already exists.
- **Speech**: `whisper_ros` (whisper.cpp + Silero VAD, Jazzy/Kilted, action and streaming interfaces) and `audio_common` (PortAudio capture/playback, espeak TTS `say` action) from the same maintainer (https://github.com/mgonzs13/whisper_ros, https://github.com/mgonzs13/audio_common). Both are one-person projects, so pin versions.
- **Kinect v1 (Xbox 360)**: no official driver. `fadlio/kinect_ros2` (libfreenect-based, single device) and the Jazzy-updated fork `benni-tec/ros2_kinect360` are what exists; a Jazzy-on-Pi build log reports that after building libfreenect from source "it just worked" (https://github.com/fadlio/kinect_ros2, https://github.com/benni-tec/ros2_kinect360, https://hackaday.io/project/203634-trippy-a-sawppy-variant/log/242375-kinect-v1-in-ros2-jazzy-on-raspberry-pi). libfreenect2 is for Kinect v2 only.
- **Cameras / OpenCV**: `cv_bridge` + `image_pipeline` are standard; note the numpy<2 ABI pin described in section 2. OAK-D: depthai-ros v3 supports Humble/Jazzy/Kilted (Jazzy via the `-v3` suffixed package from the ROS testing repo) (https://docs.luxonis.com/software-v3/depthai/ros.md, https://discuss.luxonis.com/d/6915-depthai-ros-v321-released).
- **ros2ai**: CLI helper only, not a controller (section 6).

## 9. Extension model and configuration

A two-robot workspace in ROS 2 looks like:
```
ros2_ws/src/
  inmoov_description/   # xacro + meshes (+ ros2_control xacro if used)
  inmoov_bringup/       # launch/*.launch.py, config/*.yaml
  inmoov_hw/            # rclpy serial bridge(s) to Nervo/Teensy
  spotmicro_description/, spotmicro_bringup/, spotmicro_hw/
  common_msgs/          # custom .msg/.srv/.action (ament_cmake, even for Python users)
  brain/                # rclpy nodes: LLM agent, speech, behaviours
```
- **Launch + params**: Python launch files compose nodes and load YAML parameter files; Lyrical's YAML type tags remove a classic foot-gun (release notes above). Parameters are per-node, typed, introspectable (`ros2 param dump` to YAML), and changeable at runtime with callbacks, which is a natural fit for incremental servo-range calibration: store `min/max/center/inverted` per joint in a YAML that is git-tracked, mutate with `ros2 param set`, dump back to the file.
- **xacro** parameterises the URDF so one description serves real, mock and sim hardware (the Sentience InMoov package does exactly this).
- **Composition** (loading many nodes into one process to cut IPC and CPU) is C++-only via `rclcpp_components`; Python nodes are separate processes (https://docs.ros.org/en/jazzy/Concepts/Intermediate/About-Composition.html). On a Pi that is a real cost for a 30-node Python graph; `AsyncNode` (Lyrical) is the Python-side mitigation.
- **"Version-controlled robot config"** maps cleanly: description (URDF/xacro), params (YAML), launch (Python) and firmware all live in git; MCAP bags are the data side. What ROS 2 does not give you is schema validation or migrations for those YAMLs, nor a UI to edit them.
- **Custom messages** require an `ament_cmake` package and a colcon build even if everything else is Python; this is the single most common "why is this so heavy" moment for Python developers.

## 10. Verdict for this user

**What ROS 2 gives you out of the box**
- FK/TF for every extremity from one URDF (robot_state_publisher + tf2), RViz, and a simulator pairing per LTS (Gazebo Harmonic for Jazzy, Jetty for Lyrical) plus MuJoCo via ros2_control.
- A structured flight recorder (rosbag2/MCAP) and a free, polished viewer (Foxglove) with no code.
- A JSON/WebSocket API (rosbridge) that both your web UI and the LLM tooling (ros-mcp-server) consume, so "Claude drives the robot" is a weekend, not a quarter.
- A real microcontroller story (micro-ROS on Teensy 4.1/ESP32/Pico) and existing hobby drivers (PCA9685, Dynamixel, Feetech), a Kinect v1 driver, OAK-D, Whisper STT, TTS.
- A community that already published an InMoov URDF with ros2_control and gz-sim.

**What you still build yourself**
- The calibration UX and schema (ROS params are the storage, not the workflow).
- IK sized for InMoov (MoveIt is the heavy option; pinocchio/ikpy over the URDF is the sane one).
- The web UI, REST layer, auth (basic + OAuth) and log/metric forwarding; none exist in ROS 2 beyond rosbridge's TLS and topic whitelists.
- A Spot Micro ROS 2 description/sim and gait, or a CHAMP re-parameterisation.
- The MrlComm-to-ROS bridge (or micro-ROS firmware with array-shaped topics).

**The hidden tax**
1. Build system: colcon + ament even for pure Python, `ament_cmake` for any custom message; `pyproject`/uv works only with documented glue and one unsolved shebang bug.
2. OS coupling: the LTS you pick dictates the Ubuntu and Python version on every host (Jazzy = 24.04/3.12 until 2029; Lyrical = 26.04/3.14 until 2031). Raspberry Pi OS is Tier 3 and relies on one-person deb repos; Docker is the official escape hatch. Your Mac gets RoboStack or a VM.
3. C++ at the edges: ros2_control hardware interfaces and composable nodes are C++; Python-only is viable but costs processes and CPU on a Pi.
4. Ecosystem lag per distro: Lyrical is five months old and micro-ROS, Isaac Sim, Webots and O3DE had not listed it when checked; Kilted dies in December; the safest hobby target today is Jazzy, which is already two years old.
5. Learning curve: QoS, executors, lifecycle nodes, launch DSL, MoveIt config YAMLs. The Oct 2026 MoveIt troubleshooting thread is a fair preview.
6. Observability and auth are DIY; "robot management platform" features (device registry, config editor, user accounts) do not exist in ROS 2 at all.

**Candid call.** For an experienced Python developer who dislikes heavyweight Java frameworks, going all-in on ROS 2 trades Java's weight for colcon's. You would spend the first months on packaging, OS images and C++-or-not decisions rather than on the robot. What ROS 2 is uniquely good at for you is the *model* side (URDF/TF/sim/MoveIt/MCAP/RViz-Foxglove) and the *interop* side (rosbridge/MCP). It is mediocre at the *platform* side you actually asked for (config management, web UI, auth, metrics, extension model for a Python user).

**The hybrid that fits best.** Build the core as a Python (optionally Rust-cored) platform that owns device config, calibration, the REST/web UI, auth, logs/metrics and the LLM agent, and treat ROS 2 as an optional peripheral reached through maintained bridges:
- **rosbridge protocol** (speak it from your platform, or run rosbridge against a tiny rclpy adapter): this one choice makes Foxglove, roslibjs, Vizanti and ros-mcp-server all work against you without ROS at your core. rosbridge is released for every distro as of 2026-10-05.
- **rclpy adapter process**: a single Python node that mirrors your joint state into `/joint_states` and consumes `/joint_commands`, giving you robot_state_publisher, tf2, RViz, Gazebo/MuJoCo via ros2_control mock or `gz_ros2_control`, and MoveIt when you want it. It runs only on the laptop where the simulator lives.
- **zenoh-bridge-ros2dds** (Eclipse; 1.10.1 released 2026-09-07; EPL-2.0/Apache-2.0; snap available) lets a pure-Python Zenoh client talk to a DDS-based ROS 2 graph over WAN/WiFi without rclpy (https://github.com/eclipse-zenoh/zenoh-plugin-ros2dds/releases, https://snapcraft.io/zenoh-bridge-ros2dds). It is maintained; the caveat is that it "cannot interoperate" with graphs running `rmw_zenoh_cpp`, so pick Fast DDS (the default) on the ROS side if you use it.
- **MCAP via the Foxglove SDK** (MIT, Python wheels) gives you Foxglove-grade logging and replay with zero ROS dependency.
- **micro-ROS is optional too**: the same Teensy firmware can expose a plain framed serial protocol; if you later want it on the ROS graph, micro-ROS or a 100-line rclpy bridge gets you there.

That design keeps the Python experience you want, lets you adopt Jazzy on one laptop for simulation and MoveIt without forcing Ubuntu on the Pi, and keeps the door open to going ROS-native later if the platform work turns out to be the part you did not enjoy.

---

## Sources

Official ROS 2 / OSRF
- ROS 2 distributions table: https://raw.githubusercontent.com/ros2/ros2_documentation/rolling/source/Releases.rst
- Lyrical release notes: https://raw.githubusercontent.com/ros2/ros2_documentation/rolling/source/Releases/Release-Lyrical-Luth.rst
- Lyrical release announcement: https://discourse.openrobotics.org/t/ros-2-lyrical-luth-released/55021
- Kilted release notes: https://raw.githubusercontent.com/ros2/ros2_documentation/rolling/source/Releases/Release-Kilted-Kaiju.rst
- REP 2000: https://raw.githubusercontent.com/ros-infrastructure/rep/master/rep-2000.rst
- Fast DDS remains default (eProsima, 2026-05-25): https://discourse.openrobotics.org/t/ros-2-lyrical-luth-and-11-years-of-fast-dds-as-ros-2-default-middleware/55062
- rmw_zenoh README: https://github.com/ros2/rmw_zenoh/blob/rolling/README.md ; Tier-1 tracker: https://github.com/ros2/rmw_zenoh/issues/265
- Raspberry Pi how-to: https://raw.githubusercontent.com/ros2/ros2_documentation/jazzy/source/How-To-Guides/Installing-on-Raspberry-Pi.rst
- Using Python packages / venv: https://docs.ros.org/en/rolling/How-To-Guides/Using-Python-Packages.html
- Logging concepts (mirror): https://docs.vulcanexus.org/en/jazzy/ros2_documentation/source/Concepts/Intermediate/About-Logging.html
- Composition: https://docs.ros.org/en/jazzy/Concepts/Intermediate/About-Composition.html
- URDF + robot_state_publisher tutorial: https://docs.ros.org/en/jazzy/Tutorials/Intermediate/URDF/Using-URDF-with-Robot-State-Publisher.html ; tf2: https://docs.ros.org/en/jazzy/Tutorials/Intermediate/Tf2/Tf2-Main.html
- rosbag2 README (MCAP default): https://raw.githubusercontent.com/ros2/rosbag2/rolling/README.md
- SROS2: https://github.com/ros2/sros2/tree/jazzy ; DDS-Security design: https://design.ros2.org/articles/ros2_dds_security.html
- ros2_tracing: https://github.com/ros2/ros2_tracing ; https://index.ros.org/r/ros2_tracing/

Ubuntu / Pi
- Ubuntu 26.04 Python 3.14 transition: https://transitions.ubuntu.com/html/python3.14-default.html
- Ubuntu Pi images: https://ubuntu.com/download/raspberry-pi
- rospian (Jazzy on Pi OS Trixie): https://discourse.openrobotics.org/t/native-ros-2-jazzy-debian-packages-for-raspberry-pi-os-debian-trixie-arm64/51965 ; https://github.com/rospian/rospian-repo
- Lyrical deb for Trixie: https://github.com/Ar-Ray-code/rpi-bullseye-ros2
- RoboStack getting started: https://robostack.github.io/GettingStarted.html ; RoboStack Gazebo note: https://github.com/C-O-R-A/.github/issues/42
- Docker on Pi: https://www.hackster.io/nilutpolkashyap/running-ros-2-with-docker-on-raspberry-pi-d7d079
- TurtleBot 4 on Pi 5 load figures: https://github.com/turtlebot/turtlebot4/discussions/517
- Real-time Pi image: https://discourse.openrobotics.org/t/real-time-raspberry-pi-ros-2-image-updated-for-jazzy-and-24-04/45047

Python packaging
- uv field report (2026-08-02): https://discourse.openrobotics.org/t/uv-on-ros-2-a-field-report-on-workspace-level-virtual-environments-five-failure-modes-and-minimal-colcon-ament-proposals/57111
- "Letting Python Be Python" (2026-02): https://discourse.openrobotics.org/t/letting-python-be-python-should-ros-2-be-less-strict-with-the-python-ecosystem-notably-pip-conda-venv/52385
- colcon-uv: https://github.com/nzlz/colcon-uv ; venv issue: https://github.com/ros2/ros2/issues/1094

Microcontrollers
- micro_ros_arduino: https://github.com/micro-ROS/micro_ros_arduino
- micro_ros_platformio: https://github.com/micro-ROS/micro_ros_platformio
- micro_ros_espidf_component: https://github.com/micro-ROS/micro_ros_espidf_component
- micro_ros_raspberrypi_pico_sdk: https://github.com/micro-ROS/micro_ros_raspberrypi_pico_sdk ; Pico W fork: https://github.com/NITKK-ROS-Team/micro_ros_raspberrypi_pico_sdk
- rmw_microxrcedds (static pools): https://github.com/micro-ROS/rmw_microxrcedds ; memory management: https://docs.vulcanexus.org/en/iron/rst/tutorials/micro/memory_management/memory_management.html ; parameter server: https://micro.ros.org/docs/tutorials/programming_rcl_rclc/parameters/
- micro-ROS vs rosserial: https://micro.ros.org/docs/overview/comparison
- Teensy 4.1 specs: https://www.pjrc.com/store/teensy41.html
- Serial-bridge pattern: https://github.com/benbongalon/ros_arduino_bridge ; https://answers.ros.org/question/364894/ros2-serial-communication-with-arduino ; https://github.com/anasderkaoui/ROS2-and-Arduino-serial-communication

Control / kinematics
- ros2_control supported devices: https://control.ros.org/jazzy/doc/supported_robots/supported_robots.html ; writing a hardware component: https://control.ros.org/jazzy/doc/ros2_control/hardware_interface/doc/writing_new_hardware_component.html
- PCA9685 ros2_control: https://github.com/rosblox/pca9685_ros2_control ; announcement: https://discourse.openrobotics.org/t/ros2-control-hardware-interface-for-adafruit-16-channel-pwm-servo-bonnet-for-raspberry-pi-pca9685/31772
- Dynamixel: https://github.com/ROBOTIS-GIT/dynamixel_hardware_interface
- MoveIt 2 binaries: https://moveit.ai/install-moveit2/binary/ ; repo: https://github.com/moveit/moveit2 ; Jazzy release request: https://github.com/moveit/moveit2/issues/3887 ; 3-joint arm troubleshooting (2026-10-02): https://discourse.openrobotics.org/t/moveit-2-setup-assistant-tutorial-custom-3-joint-arm-troubleshooting-guide-ros-2-jazzy/58541
- pinocchio ROS package: https://index.ros.org/p/pinocchio/ ; ikpy: https://ikpy.readthedocs.io/en/stable/chain.html ; pykin: https://pypi.org/project/pykin/

Simulation
- Gazebo/ROS compatibility: https://gazebosim.org/docs/latest/ros_installation/ ; Jetty Ubuntu install: https://gazebosim.org/docs/jetty/install_ubuntu/
- Headless speed note: https://sarcam.readthedocs.io/dev/simulation.html
- mujoco_ros2_control: https://github.com/ros-controls/mujoco_ros2_control ; https://control.ros.org/jazzy/doc/mujoco_ros2_control/doc/index.html
- webots_ros2: https://docs.ros.org/en/jazzy/p/webots_ros2/ ; https://github.com/cyberbotics/webots_ros2
- Isaac Sim 5.1 ROS: https://docs.isaacsim.omniverse.nvidia.com/5.1.0/installation/install_ros.html ; Kilted thread: https://forums.developer.nvidia.com/t/ros2-kilted-support-for-isaacsim-6-0-5-1/357516
- O3DE ROS 2 Gem: https://docs.o3de.org/docs/user-guide/gems/reference/robotics/ros2/
- InMoov: https://github.com/Sentience-Robotics/inmoov_urdf ; https://github.com/Sentience-Robotics/inmoov_ros_sim ; https://github.com/Artur-Fedjukevits/inmoov_ros2 ; https://github.com/MyRobotLab/inmoov_ros
- Spot Micro: https://github.com/mike4192/spotMicro ; https://github.com/Coldport/SpotMicroROS2 ; CHAMP: https://gitee.com/qlmp/champ ; Go2 Jazzy/Harmonic CHAMP config: https://github.com/khaledgabr77/unitree_go2_ros2

Web / viz / AI
- rosbridge_suite index: https://index.ros.org/r/rosbridge_suite/ ; rosbridge_server params: https://index.ros.org/p/rosbridge_server/ ; ros2-web-bridge (unmaintained): https://github.com/RobotWebTools/ros2-web-bridge ; rosauth history: https://answers.ros.org/question/280795/rosbridge-authentication-and-user-roles/
- foxglove-sdk: https://github.com/foxglove/foxglove-sdk ; foxglove_bridge index: https://index.ros.org/p/foxglove_bridge/
- Foxglove 2.0 announcement (2024-03-11): https://discourse.openrobotics.org/t/foxglove-2-0-integrated-ui-new-pricing-and-open-source-changes/36583 ; pricing: https://foxglove.dev/pricing ; last OSS Studio: https://github.com/AD-EYE/foxglove-opensource
- Vizanti: https://discourse.openrobotics.org/t/vizanti-mission-planner-jazzy-release-rws-other-news/40333
- FastAPI-vs-rosbridge comparison (secondary): https://skillshub.wtf/arpitg1304/robotics-agent-skills/ros2-web-integration
- ROSA: https://github.com/nasa-jpl/rosa ; ros-mcp-server: https://github.com/robotmcp/ros-mcp-server ; ros2ai: https://github.com/fujitatomoya/ros2ai ; RAI: https://github.com/RobotecAI/rai
- whisper_ros: https://github.com/mgonzs13/whisper_ros ; audio_common: https://github.com/mgonzs13/audio_common
- Kinect v1: https://github.com/fadlio/kinect_ros2 ; https://github.com/benni-tec/ros2_kinect360 ; https://hackaday.io/project/203634-trippy-a-sawppy-variant/log/242375-kinect-v1-in-ros2-jazzy-on-raspberry-pi
- OAK-D: https://docs.luxonis.com/software-v3/depthai/ros.md ; https://discuss.luxonis.com/d/6915-depthai-ros-v321-released
- ros-opentelemetry: https://discourse.openrobotics.org/t/ros2-x-opentelemetry-end-to-end-telemetry-for-robotics/50658 ; ros2_pulse: https://github.com/TanayK07/ros2_pulse

Bridges
- zenoh-plugin-ros2dds releases: https://github.com/eclipse-zenoh/zenoh-plugin-ros2dds/releases ; snap: https://snapcraft.io/zenoh-bridge-ros2dds
