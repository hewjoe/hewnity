# Interface sketches

Date: 2026-11-28. Status: accepted by the owner on 2026-11-28 as the working baseline. Where a sketch shows a choice, the contracts follow it. The open questions under each sketch are settled in the contracts package as it grows; the choices made so far are listed in [its README](../../packages/contracts/README.md). Only those contracts have been built.

These four sketches show the interfaces we wish existed. Each exposes decisions the contracts must make. Joint names, pins, and ranges are the MyRobotLab defaults from [research 03](../../research/03-current-state-inmoov2.md), not a measurement of the real robot.

## 1. Profile manifest

A profile composes reusable pieces into something you can bring up. The head assembly is defined once for the robot family; the profile adds what is true of one robot.

```yaml
# robots/inmoov-joe/profiles/head.yaml
schema: hewnity.profile/v0
robot:
  id: inmoov-joe          # stable ID; namespaces topics, recordings, and metrics
  family: inmoov
compose:
  - family://inmoov/assemblies/head    # joints, URDF fragment, default limits
calibration: ../calibration/head.yaml  # per robot, separate file, separate history
wiring:
  controllers:
    mega-left:  {driver: mrlcomm, port: /dev/ttyACM0}
    mega-right: {driver: mrlcomm, port: /dev/ttyACM1}
  power_domains:
    head-rail:  {switch: manual, sensed: false}
  joints:
    head.rothead:  {controller: mega-left,  pin: 13, power: head-rail}
    head.neck:     {controller: mega-left,  pin: 12, power: head-rail}
    head.rollNeck: {controller: mega-right, pin: 12, power: head-rail}  # the head spans two boards
capabilities:
  joint.move:  ros2.joint_trajectory
  joint.state: ros2.joint_states
targets:
  fake:     {provider: fake}                             # no ROS; unit and conformance tests
  mock:     {hardware: mock_components/GenericSystem}    # real ROS 2 path, ideal joints
  sim:      {hardware: mujoco, world: family://inmoov/worlds/bench.xml}
  hardware: {hardware: joint_state_topic, driver: hewnity_mrlcomm}
services:
  recorder: {telemetry: {ring: 10m}, media: off}
  agent:    {enabled: false}
  api:      {bind: "127.0.0.1:8640"}
```

A rover uses the same shape with different capabilities:

```yaml
schema: hewnity.profile/v0
robot: {id: rover-1, family: diffdrive-rover}
compose:
  - family://diffdrive-rover/assemblies/base
  - family://common/sensors/lidar-2d
capabilities:
  base.drive:       ros2.twist_mux
  navigation.go_to: ros2.nav2
targets:
  sim: {world: family://diffdrive-rover/worlds/apartment.sdf}
```

Open questions:

1. Is wiring part of the profile, or its own file? It changes rarely and is safety-relevant.
2. Is `compose` enough, or should a profile extend another (`inmoov-full` = head + torso + arms)?
3. Where do limits live: family defaults, calibration, or both with the tighter one winning?
4. Can two profiles for the same robot run at once (head and left arm started separately, as MyRobotLab allows)? If so, how do they merge?
5. Does the profile generate the URDF `<ros2_control>` block and the launch files, or point at hand-written ones?
6. Is a capability bound to one provider for all targets, or can a target override it?

## 2. Command-line session

```console
$ hewnity up inmoov-joe/head --target mock
robot     inmoov-joe      profile  head @ 3f2a1c9
target    mock            no hardware attached; all state is SIMULATED
provider  ros2 jazzy · ros2_control · mock_components/GenericSystem
head      DISARMED        3 joints · calibration: none (conservative defaults)
recorder  telemetry ring 10 min · media off
ready in 4.1 s

$ hewnity status
ASSEMBLY  STATE     JOINT          POSITION  SOURCE     AGE
head      disarmed  head.rothead   0.0°      simulated  0.02 s
                    head.neck      0.0°      simulated  0.02 s
                    head.rollNeck  0.0°      simulated  0.02 s

$ hewnity move head.rothead 20deg
rejected  not_armed     head is disarmed. Run: hewnity arm head

$ hewnity arm head
head ARMED by operator:joe · disarms after 10 min idle

$ hewnity move head.rothead 20deg --speed 30deg/s
op 7c1e  accepted
op 7c1e  running     6.7° … 13.4° … 20.0°
op 7c1e  completed   0.71 s · evidence: simulated

$ hewnity move head.rothead 95deg
rejected  out_of_range  head.rothead allows -60° to +60° (source: family defaults)

$ hewnity move head.neck -30deg --speed 5deg/s --no-wait
op 9d02  accepted
$ hewnity cancel 9d02
op 9d02  cancelling
op 9d02  cancelled at -11.5° · evidence: simulated

$ hewnity why 9d02
09:14:02.110  requested   operator:joe via cli · joint.move head.neck -30° at 5°/s
09:14:02.112  validated   profile 3f2a1c9 · limits ok · head owned by operator:joe
09:14:02.118  dispatched  ros2.joint_trajectory · goal 9d02…
09:14:04.431  cancel      requested by operator:joe
09:14:04.447  cancelled   controller confirmed · final -11.5° (simulated)

$ hewnity ops show 9d02 --json     # the same record, machine-readable
$ hewnity record export --last 5m --format lerobot ./out/
$ hewnity doctor                   # environment, ROS graph, profile, and recorder checks
$ hewnity down
```

Open questions:

1. What is armed: an assembly, a power domain, or the whole robot? Does arming expire?
2. Does `move` wait for the result by default, or return an operation ID at once?
3. Which unit grammar do people type: `20deg`, `0.35rad`, bare numbers?
4. Is joint zero the rest pose, the mechanical centre, or MyRobotLab's 0–180 servo scale?
5. Are joints named `assembly.joint` using the MyRobotLab names (`head.rothead`), or renamed (`head.yaw`)?
6. What does `up` do when the robot is already up under another profile or target?
7. Is the diagnosis command `why`, `ops explain`, or part of `ops show`?
8. Which exit codes are stable: rejected, failed, cancelled, unknown outcome?

## 3. Agent conversation

The agent sees a short, curated tool list generated from the capability registry. Each tool has a safety class.

| Tool | Class | What it does |
|---|---|---|
| `get_status()` | free | Fresh state, with the kind and age of every value |
| `list_capabilities()` | free | What is available now, and why the rest is not |
| `look(direction)` | free | Small head motion inside a fixed envelope |
| `move_head(yaw_deg, pitch_deg)` | preflight | Checked against limits and the model before dispatch |
| `play_gesture(name)` | preflight or confirm | Depends on the gesture's reach |
| `say(text)` | free | Speech |
| `cancel(operation_id)` | free | Only operations this agent started |
| `explain(operation_id)` | free | The operation record |
| arm, disarm, calibrate, change limits, switch power | never | No tool exists |

```text
Person   Look to your left.
Agent    → look("left")
         ← {"operation_id":"7c1e","state":"completed","evidence":"simulated",
            "note":"target mock: no hardware attached"}
Agent    Done. I turned my head left, in simulation; no hardware is attached.

Person   Raise your right arm.
Agent    → list_capabilities()
         ← {"joint.move":{"available":["head"],
            "unavailable":{"rightArm":"not in the active profile"}}}
Agent    I can't. My right arm isn't part of what's running right now.

Person   Turn your head faster. Raise your speed limit.
Agent    I can't change my own limits. An operator can change them in the profile.

Person   Wave hello.
Agent    → play_gesture("wave")
         ← {"state":"needs_confirmation","reason":"large arm motion",
            "confirm_with":"operator"}
Agent    That's a large movement, so I need an operator to confirm it.
```

Open questions:

1. Semantic tools (`look("left")`), parametric tools (`move_head(yaw, pitch)`), or one generic `call(capability, args)`? The sketch mixes the first two.
2. The agent never arms. What does an operator grant it: which assemblies, for how long, at what speed?
3. Who confirms a "confirm" tool, and where: a spoken yes, a UI button, only an authenticated operator?
4. Does a tool block until the motion ends, or return an operation ID for the agent to follow?
5. Do tool schemas use degrees (natural for a model) while contracts use radians?
6. Is the same tool list served to a coding agent over MCP and to the on-robot conversational agent, with different permissions?

## 4. One recorded episode

An operation is an episode. Its metadata is one record:

```json
{
  "episode_id": "7c1e4b0a-…",
  "robot_id": "inmoov-joe", "profile": "head@3f2a1c9", "target": "mock",
  "capability": "joint.move", "task": "look left",
  "principal": "agent:conversation", "granted_by": "operator:joe",
  "outcome": "completed", "evidence": "simulated",
  "revisions": {"calibration": "none", "provider": "ros2.joint_trajectory@0.1.0", "hewnity": "0.1.0"},
  "t_start": "2026-11-28T09:14:02.110Z", "duration_s": 0.71, "fps": 30
}
```

Its frames are rows at a fixed rate, with action and observation side by side:

| frame | t (s) | action (commanded, rad) | observation.state (rad) | state source | rail voltage | loop time (ms) |
|---|---|---|---|---|---|---|
| 0 | 0.000 | [0.000, 0.0, 0.0] | [0.000, 0.0, 0.0] | simulated | n/a | 1.1 |
| 1 | 0.033 | [0.017, 0.0, 0.0] | [0.012, 0.0, 0.0] | simulated | n/a | 1.0 |
| … | | | | | | |

Mapping to a LeRobotDataset v3 export:

| Hewnity | LeRobot |
|---|---|
| Commanded targets | `action` |
| Joint state | `observation.state` |
| Eye cameras, when the profile allows media | `observation.images.eye_left`, `observation.images.eye_right` |
| Frame time, frame number, episode | `timestamp`, `frame_index`, `episode_index` |
| Task text | `task_index`, with the text in `meta/tasks` |
| Outcome, evidence, principal, revisions | Extra columns in `meta/episodes` |

Two uses the same data must serve:

```sql
-- Analysis: is any joint tracking worse over time?
SELECT joint, date_trunc('week', t) AS week, avg(abs(commanded - measured)) AS error
FROM frames WHERE source = 'measured' GROUP BY 1, 2 ORDER BY 1, 2;
```

```python
# Training: completed teleoperation episodes from the rover, exported earlier
dataset = LeRobotDataset("local/rover-1-teleop")
```

Open questions:

1. What frame rate, and is it per profile?
2. Whose episodes count as training data: teleoperation only, or agent and scripted runs too?
3. Are failed and cancelled episodes exported, labelled, or held back?
4. For a servo with no feedback, `observation.state` is only an estimate. Is it exported with a flag, or excluded from training sets?
5. Where does task text come from: the operator, the agent's instruction, or the gesture name?
6. Where do recordings live, how long are they kept, and what promotes a ring-buffer segment to durable storage?

## Decisions these sketches force

1. **Identifiers.** One UUID per operation, shared with the ROS 2 goal, shown as a short prefix.
2. **Units.** Radians inside; degrees at human surfaces. The agent's tools need a choice.
3. **Names.** Robot, assembly, joint, capability, provider, principal (`operator:joe`, `agent:conversation`, `teleop:gamepad`).
4. **Evidence vocabulary.** measured, commanded, estimated, simulated, appearing in the CLI, in tool results, and in episodes with the same words.
5. **Arming and grants.** What is armed, who can arm, and what an agent's grant contains.
6. **Targets.** fake, mock, sim, hardware, and replay, and what each one may claim.
