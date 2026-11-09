# 03. Current State: InMoov2 on MyRobotLab

Research session 1 of the MyRobotLab replacement project. Date: 2026-10-17.
Sources: `/Users/hewjoe/git/myrobotlab` (branch `develop`, HEAD `c86c28975`) for the Java `InMoov2*` services and `*Config` classes, and `/Users/hewjoe/git/InMoov2` (HEAD `5715ec6b`) for the gesture library, Python glue, AIML bots and web panel. The InMoov2 repo's commit volume peaked at 1,077 in 2023 and fell to 143 in 2025 and 14 so far in 2026; 2,599 of its commits are by Gaël Langevin.

## Key takeaways for the replacement

1. **The robot is a peer tree, and partial robots already work.** `i01` composes head, two arms, two hands, torso, two Arduinos, sensors, ear, mouth, chatbot, trackers and an FSM. Every part null-checks its servos, so head-only or one-arm configurations run. This is the behaviour your four-zone build depends on and must be kept as a first-class concept (a "zone" with its own power domain, controller and health).
2. **There is no zone or power-domain concept.** "Enable/disable" means PWM on/off per servo; nothing detects an offline board after connect, nothing surfaces "left arm offline" to behaviour, and the Nervo power-relay script is marked "NEED FIXING". The default wiring also puts head, torso and left limb on the left Mega, which does not match a four-zone power split.
3. **Calibration is manual slider work with no protection.** Limits live in a per-servo linear mapper (input min/max, output min/max, invert, clip). The Servo panel exposes sliders and a sweep toggle; there is no wizard, no current sensing, no stall detection, and enabling a servo snaps it to the last commanded position. "Slow approach" exists only as convention in a few gestures.
4. **Config is generated, not authored.** No servo YAML is checked into either repo; every per-robot file is generated at runtime from Java `getDefault()` plans into `data/config/<set>/i01.<part>.<servo>.yml`, with all defaults expanded. Topology, calibration and behaviour are not separable, and the `i01` name is baked into Java, AIML, gestures and 3D mappings.
5. **The gesture library is the most valuable asset to carry forward.** 223 Jython gesture files plus two apps use a small API (`moveHead`, `moveArm`, `moveHand`, `moveTorso`, `setXSpeed`, `rest`, `finishedGesture`, `speak`). Keeping those signatures as a compatibility shim makes the library portable to Python 3. Capture-to-code and the ServoMixer pose recorder are worth re-providing.
6. **Behaviour is split across three generations.** Java `InMoov2`, dormant Jython state handlers in `InMoov2.py` (gated by `execScript=false`), and older `life/*.py` clock scripts plus AIML. Dead paths include `setBatteryLevel`, `telepresence`, `MoveRandomize.py`, hand sensors, and the `random` state that is never fired.
7. **The interaction contract is clean and reusable:** ear publishes text, chatbot responds, HTML filter, mouth speaks, mouth mutes ear while speaking; actions reach Python through AIML `<oob>` tags; system events are narrated through the chatbot; LLM prompts are injected with predicates, time and date, and `*expression*` tokens drive face gestures. The newest commit adds a VLM that describes an OpenCV frame via Ollama and llava.
8. **"Answer from local state" is ad hoc.** Battery is the host laptop's battery; "how are you" is canned AIML; time comes from AIML date tags; distance comes from a gesture that reads a global. There is no unified robot-state model for an agent to query.
9. **Kinematics are a TODO.** A four-link DH chain for the arm carries comments like "TODO specify this correctly" and "probably inverted"; there is no URDF, no mass data, and the 3D twin is a 67 MB opaque JMonkeyEngine scene. The joint-to-node mappings in `InMoov2Config` are a useful reference for axes and ranges only.
10. **Speech input depends on Chrome.** The default ear is `WebkitSpeechRecognition`, which requires the browser tab to be open; the only alternative is Sphinx.

## What a four-zone builder needs that MRL cannot give

- Typed zones with power-domain awareness: present/absent/offline, per-zone enable, ramped (read-back or slow-approach) enable, per-zone calibration files.
- Offline-zone detection surfaced to behaviour and to the agent, with gesture guards generated from available zones rather than hand-written `isStarted` checks.
- Python 3, a URDF-backed model, a unified robot-state model, and calibration with overshoot and stall protection.

## Hard-coded assumptions to make configurable

Robot and controller names (`i01`, `i01.left`, `i01.right`); Arduino Mega plus MrlComm as the only default controller and its pin numbers; the integer 0-180 degree servo model end to end; 16-pixel NeoPixel ring indices; finger sensors on A0-A4; Chrome ear and MaryTTS voice; locale lists duplicated in four files; timings (1 s heartbeat, 15 min sleep, 120 s power-down, PID gains); paths (`data/config`, `data/InMoov2`, OakD posting to `localhost:8888`, Ollama at `localhost:11434`); the i2Head v2 face servos that exist only as names.

---

# Detailed report (agent-produced, hand spot-checked)


Sources: `/Users/hewjoe/git/myrobotlab` (branch `develop`, HEAD c86c28975) and `/Users/hewjoe/git/InMoov2` (HEAD 5715ec6b). Paths below are absolute; line numbers are from those checkouts.

## 1. Robot composition

### Peer tree

`InMoov2` is a `Service<InMoov2Config>` whose body is a tree of **peers** declared in `InMoov2Config.getDefault()` (`/Users/hewjoe/git/myrobotlab/src/main/java/org/myrobotlab/service/config/InMoov2Config.java:173-212`). Every peer is named `<robot>.<key>`, so with the conventional robot name `i01` you get `i01.head`, `i01.head.jaw`, `i01.left`, etc. Only `audioPlayer`, `chatBot`, `htmlFilter` and the global `log` auto-start; every body part, board and sensor has `autoStart=false` and is started on demand (`startPeer`).

```
i01 (InMoov2)
├─ left, right            Arduino (MrlComm) – the two "Mega" boards; controller3/controller4 spare Arduinos
├─ head                   InMoov2Head  -> jaw eyeX eyeY rothead neck rollNeck eyelidLeft eyelidRight (+15 "i2Head" v2 face servos, autoStart=false)
├─ leftArm / rightArm     InMoov2Arm   -> omoplate shoulder rotate bicep
├─ leftHand / rightHand   InMoov2Hand  -> thumb index majeure ringFinger pinky wrist  (+ finger-tip sensor pins A0-A4)
├─ torso                  InMoov2Torso -> topStom midStom lowStom
├─ ear (WebkitSpeechRecognition)  mouth (MarySpeech) + mouth.audioFile  mouthControl  audioPlayer
├─ chatBot (ProgramAB) -> htmlFilter -> mouth ;  llm (LLM) ; python (global Python/Jython) ; py4j
├─ opencv, openni (Kinect), oakd (OakD via py4j), imageDisplay, leap (LeapMotion), webxr
├─ headTracking, eyeTracking (Tracking) + pid (Pid)
├─ pir (Pir), ultrasonicLeft/Right (UltrasonicSensor), neoPixel (NeoPixel)
├─ fsm (FiniteStateMachine), random (Random), servoMixer, simulator (JMonkeyEngine), openWeatherMap, vertx
```

Part services hold typed references to their servos (`InMoov2Arm.startService()` at `InMoov2Arm.java:119-125` calls `startPeer` for each servo; `InMoov2Head.startService()` at `InMoov2Head.java:44-55` uses `getPeer`, i.e. does *not* start them). Every group method null-checks each servo, which is what makes partial robots work (see §3).

### Servo table (defaults from the `*Config.getDefault()` plans)

Sources: `InMoov2HeadConfig.java:41-172`, `InMoov2ArmConfig.java:16-85`, `InMoov2HandConfig.java:19-123`, `InMoov2TorsoConfig.java:16-62`, all under `/Users/hewjoe/git/myrobotlab/src/main/java/org/myrobotlab/service/config/`. There are **no servo YAML files in the InMoov2 data repo**; the only `.yml` in `src/main/resources/resource/InMoov2{Head,Arm,Hand,Torso}/` are peer-type skeletons without pins or limits. The real per-robot YAML is generated at runtime into `data/config/<set>/i01.head.jaw.yml` etc. (see §2). `ServoConfig` fields (`ServoConfig.java:10-32`): `autoDisable, enabled, idleTimeout, pin, rest, speed, inverted, clip, minIn, maxIn, minOut, maxOut, sweepMin, sweepMax, controller, synced`. All rows below: `clip=true`, `inverted=false`, `autoDisable=true`, `idleTimeout=3000 ms`, `minIn/maxIn` = input range, `minOut/maxOut` = output (physical) range. Speed is degrees/second; `null` = unlimited (firmware jumps).

| Logical name | Zone | Board (default) | Pin | In min-max | Out min-max | Rest | Speed | Notes |
|---|---|---|---|---|---|---|---|---|
| head.jaw | head | i01.left | 26 | 0-180 | 10-25 | 10 | 500 | driven by `mouth.audioFile.publishPeak` |
| head.eyeX | head | i01.left | 22 | 0-180 | 60-120 | 90 | null | eyeTracking pan |
| head.eyeY | head | i01.left | 24 | 0-180 | 60-120 | 90 | null | eyeTracking tilt |
| head.rothead | head | i01.left | 13 | 0-180 | 30-150 | 90 | 45 | `enabled=false` (de-energised until first move); headTracking pan |
| head.neck | head | i01.left | 12 | 0-180 | 20-160 | 90 | 45 | `enabled=false`; headTracking tilt |
| head.rollNeck | head | **i01.right** | 12 | 0-180 | 20-160 | 90 | 45 | `enabled=false` |
| head.eyelidLeft | head | **i01.right** | 24 | 0-180 | 0-180 | 0 | 50 | `enabled=false` |
| head.eyelidRight | head | **i01.right** | 22 | 0-180 | 0-180 | 0 | 50 | `enabled=false` |
| head.{forheadLeft/Right, eyelidLeft/RightUpper, eyelidLeft/RightLower, eyeLeft/RightLR, eyeLeft/RightUD, eyebrowLeft/Right, cheekLeft/Right, upperLip} | head (i2Head v2) | unset | unset | 0-180 | 0-180 | 90 | null | 15 servos, `autoStart=false`, no defaults beyond `ServoConfig` (`InMoov2HeadConfig.java:21-39`) |
| leftArm.omoplate / rightArm.omoplate | arm | i01.left / i01.right | 11 | 10-80 | 10-80 | 10 | 45 | |
| leftArm.shoulder / rightArm.shoulder | arm | i01.left / i01.right | 10 | 0-180 | 0-180 | 30 | 45 | |
| leftArm.rotate / rightArm.rotate | arm | i01.left / i01.right | 9 | 40-180 | 40-180 | 90 | 45 | |
| leftArm.bicep / rightArm.bicep | arm | i01.left / i01.right | 8 | 0-90 | 0-90 | 0 | 45 | |
| leftHand.thumb / rightHand.thumb | hand | i01.left / i01.right | 2 | 0-180 | 0-180 | 0 | 45 | |
| leftHand.index / rightHand.index | hand | same | 3 | 0-180 | 0-180 | 0 | 45 | |
| leftHand.majeure / rightHand.majeure | hand | same | 4 | 0-180 | 0-180 | 0 | 45 | |
| leftHand.ringFinger / rightHand.ringFinger | hand | same | 5 | 0-180 | 0-180 | 0 | 45 | |
| leftHand.pinky / rightHand.pinky | hand | same | 6 | 0-180 | 0-180 | 0 | 45 | |
| leftHand.wrist / rightHand.wrist | hand | same | 7 | 0-180 | 0-180 | 0 | 45 | |
| torso.topStom | torso | i01.left | 27 | 0-180 | 60-120 | 90 | 20 | |
| torso.midStom | torso | i01.left | 28 | 0-180 | 60-120 | 90 | 20 | |
| torso.lowStom | torso | i01.left | 29 | 0-180 | 0-180 | 90 | 20 | |

The arm/hand board is chosen purely by *name suffix* (`name.endsWith("leftArm") -> "i01.left"`, with the author's own `FIXME - still terrible to have a i01 here` at `InMoov2ArmConfig.java:16-21`). Note the default wiring puts **head, torso and left limb on the left Mega** and the right limb plus rollNeck/eyelids on the right Mega, which does not match a 4-zone power split.

### Non-servo devices

| Device | Service / peer | Default wiring (`InMoov2Config.java`) |
|---|---|---|
| USB camera | `opencv` (OpenCV) | `flip` toggle via UI; feeds `headTracking`/`eyeTracking` (lines 447-464) |
| Kinect | `openni` (OpenNi) | used for "copy gestures" (`InMoov2/services/E_OpenNi.py`) |
| OAK-D | `oakd` (OakD, py4j subprocess) | `publishClassification -> i01` (line 560); python side posts to `http://localhost:8888/api/service/i01/publishClassification` (`resource/OakD/mrl_callbacks.py:33`) |
| PIR | `pir` | pin `D23` on `i01.left`, publishes `publishPirOn/Off` to i01 (lines 399-403) |
| Ultrasonic x2 | `ultrasonicLeft/Right` | **both** trigger 64 / echo 63 (lines 246-252) |
| NeoPixel ring | `neoPixel` | pin 2 on `i01.controller3`, 16 px, colour 12/180/212, animation "Ironman" (lines 491-499) |
| Finger-tip sensors | `InMoov2Hand.sensorPins` A0-A4, thresholds 500 | reaction code is fully commented out (`InMoov2Hand.java:505-547`) |
| Microphone | `ear` = WebkitSpeechRecognition (Chrome) | wake word per locale in `InMoov2/services/4_Ear.py:23-52` |
| Speaker | `mouth` = MarySpeech voice "Mark"; `audioPlayer`, `mouth.audioFile` | jaw sync from audio peaks (lines 566-572) |
| Leap Motion, WebXR, Joystick | `leap`, `webxr`, `onJoystickInput` | WebXR head orientation mapped to neck/rothead/roll (lines 216-229) |
| Platform motors | `MotorDualPwm` on controller3 pins 10-13 (`system/startScripts/i01_platform_start.py`) | optional |
| PCA9685 | `Adafruit16CServoDriver` via `i01_pca9685_start.py` | optional alternative servo controller |

## 2. Config layout and lifecycle

**Two layers:** (a) MRL *config sets* and (b) the InMoov2 *resource bundle*.

**(a) Config sets.** `data/config/<setName>/<serviceName>.yml`, one YAML per service, plus `runtime.yml` whose `registry` lists the services to start (`Runtime.startConfig`, `/Users/hewjoe/git/myrobotlab/src/main/java/org/myrobotlab/service/Runtime.java:2625-2672`). `start.yml` at the MRL root (created automatically) names the set to boot; `--config` overrides (`Runtime.java:4573-4578`). The set name defaults to `"default"` (`Runtime.java:195`). Saving (`Runtime.saveService`, lines 4994-5030) writes `getFilteredConfig()` for *every running service* into the set, and rewrites `start.yml`. A user creates their own set by starting the robot, adjusting things in the WebGui, then "Save Configuration" (InMoov2 tab -> `runtime.setConfig` + `runtime.saveConfig`, `InMoov2/peers/WebGui/app/service/js/InMoov2Gui.js:103-111`). A single servo can be saved with `servo.save()` (`Service.java:1728-1731`), and a part with `InMoov2Head.save()` which cascades to its servos (`InMoov2Head.java:400-419`).

Everything in a set is **auto-generated** from the Java `getDefault()` plans; the InMoov2 plan is ~70 peers with listeners, PID gains, FSM transitions, JME node mappings and Random message ranges all baked in (`InMoov2Config.java:166-587`). Hand-editing is possible (plain YAML, `!!org.myrobotlab.service.config.ServoConfig` tags) but the files are verbose and include every default, so diffs are noisy; there is no split between "robot topology", "my calibration" and "behaviour". **User-specific min/max/rest/pin/controller live only in `data/config/<set>/i01.<part>.<servo>.yml`** (fields listed above), and `data/` is not under version control in either repo (no sample set is checked in; `data/config` does not exist locally). The README's boot bullet "copy over default config sets" refers to `FileIO.extractResources()` extracting `resource/` from the jar (`Runtime.java:4562`).

**(b) InMoov2 resource bundle.** `assembly.xml` zips the InMoov2 repo into `resource/InMoov2/` and `peers/*` into `resource/` (`/Users/hewjoe/git/InMoov2/assembly.xml`). At `InMoov2.apply()` (`InMoov2.java:280-317`) MRL runs, in order: `execScript()` (InMoov2.py, **only if `config.execScript=true`, default false**, `InMoov2Config.java:158-161`), `loadAppsScripts()` (gestures/InMoovApps/*), `loadInitScripts()` (`init/InitCheckUp.py`), `loadGestures()` (every `gestures/*.py`), `startHeartbeat()`, `configToPredicates()`.

- `init/InitCheckUp.py` execs `system/Import_Libraries.py`, `Import_Functions.py`, `Robot_Satus_GlobalsVars.py`, `custom/InMoovCustom_start.py`, then `services/1_AudioFile.py … L_Llm.py`, then `life/HealthCheck.py`, `shutdown.py`, `shutdownComplete.py`, `sleepMode.py`, then `welcomeMessage()`.
- `services/` = per-peer Python glue (`initEar()`, `initMouth()`, `initLlm()`…), **not** YAML.
- `life/` = Clock-based "life" (sleep timer, tracking timer, battery heartbeat). `MoveRandomize.py`/`Move*Randomize.py` exist but are not exec'd by InitCheckUp (superseded by the Java `Random` peer).
- `custom/InMoovCustom_start.py` generates `data/InMoov2/InMoovCustom.py` on first run and execs it — the sanctioned user hook that survives upgrades.
- `minimal/` = small Python helper sets (`minimalArm.py` etc.) and per-language `earCommands_*.py`; not a config set.
- `system/startScripts/` = on-demand scripts triggered from the WebGui (`i01_llm_start.py`, `i01_pca9685_start.py`, `i01_platform_start.py`, `i2Head_syncing.py`, hand-sensor scripts).
- `python.scriptRootDir` is forced to `data/InMoov2` (`InMoov2.java:2228-2236`).

Lifecycle events are re-published as `SYSTEM_EVENT …` strings into ProgramAB (`publishEvent`, `InMoov2.java:1479-1481`; `onStarted`, lines 1288-1355), so the chatbot narrates "Starting right arm" (`peers/ProgramAB/en-US/aiml/system_event.aiml`).

## 3. Zones / standalone parts

MRL has **no zone or power-domain concept**; what exists is composable peers plus servo enable/disable:

- Each body part is an independently startable/releasable peer (`startPeer('leftArm')`, `releasePeer`), exposed as on/off buttons per part in the InMoov2 tab. The default FSM/boot does not require any part. `InMoov2.rest/enable/disable/stop/fullSpeed/waitTargetPos` just `sendToPeer` to each of the six parts (`InMoov2.java:519-526, 1722-1730`), and the part services null-check every servo, so a head-only or arm-only robot works. Gestures guard with `runtime.isStarted('i01.rightArm')` (`gestures/rest.py`, `healthCheckSequence.py`) — but most of the 223 gestures do not guard and will log warnings.
- `enable()/disable()` = `servoAttachPin/servoDetachPin` in MrlComm (PWM on/off), i.e. the only "power management". `autoDisable` is force-set to true on every Servo at InMoov2 start and whenever a servo starts (`InMoov2.java:2206-2211, 1344-1351`), with a 3 s idle timeout (`AbstractServo.java:110`). AIML has voice categories for `i01.leftArm disable` etc. (per-part de-energise).
- **Board offline:** `Arduino.connect()` waits ~4.5 s for `boardInfo`, then `error("did not get response from arduino")` (`Arduino.java:598-628`). `attachServoControl` still records the device and only sends `servoAttach` `if (isConnected())` (`Arduino.java:440-463`); on serial reconnect `reattach()` resyncs every device (`Arduino.java:482-528`). A servo whose controller service does not exist warns "could not attach to controller … not available" and sets `isAttached=false` (`AbstractServo.java:335-345`); moves are broadcast and dropped. Nothing surfaces "zone X offline" to the FSM; `systemCheck()` only counts servos with a controller into chatbot predicates (`InMoov2.java:2278-2298`).
- The old NervoBoard relay script (`services/8_NervoBoardRelay.py`) was the per-zone power relay idea and is marked "NEED FIXING FOR NIXIE".

## 4. Calibration

- **Where limits live:** `MapperLinear` per servo (`minX/maxX` input, `minY/maxY` output, `inverted`, `clip`). `Servo.processMove` clamps the *input* to `[minX,maxX]` (`Servo.java:61-64`) and `MapperLinear.calcOutput` clips/inverts to the output range (`MapperLinear.java:35-47`); the Arduino converts output degrees to 544-2400 µs (`Arduino.java:1967`). Part-level helpers: `setLimits(...)` -> `setMinMaxOutput` (`InMoov2Head.java:476-491`, `InMoov2Arm.java:395`, `InMoov2Torso.java:216`), `InMoov2Hand.map(...)` applies one mapping to all fingers (`InMoov2Hand.java:354-371`), `setRest`, `setPins`.
- **How users calibrate today:** the Servo tab (`resource/WebGui/app/service/views/ServoGui.html:116-213`): speed slider 1-201, autoDisable + idle 1-10 s, Rest button/slider, "show limits" toggle revealing input min/max and output min/max sliders (0-180) with an input/output lock, a sweep toggle (`sweep()` = oscillate between mapper min/max, `AbstractServo.java:942-958`), then `save()`. `map()` sends `map(minX,maxX,minY,maxY)` (`ServoGui.js:252-262`). The InMoov2 tab has per-part slider panels (`InMoov2HeadGui.html` etc.). No wizard; the README's `setup` state is a stub (`InMoov2.py:400-427`). `healthCheckSequence` just does `fullSpeed()` then `rest()` on each started part (`gestures/healthCheckSequence.py`), and `systemcheck.py` is a choreographed "head check / right arm check" narration.
- **Guards:** only the software clamp above. There is **no current sensing, stall detection or torque limit** anywhere (grep of Servo/AbstractServo/Arduino/MrlServo.cpp returns nothing). Firmware `MrlServo::update()` steps `currentPos` by `velocity*dt` and writes `servo->write((int)currentPos)` (`/Users/hewjoe/git/mrlcomm/MrlServo.cpp:48-82`); `velocity<0` = jump. Hazards: `attach(pin, initPos)` and `attachPin()` write the last/initial position immediately (`MrlServo.cpp:26-39`), so enabling a servo whose physical position drifted snaps it; `fullSpeed()` / `speed=null` removes the ramp; `jaw.speed=500`. "Slow approach" exists only as convention: `shutdownStartupSpeed=50` config field (unused in Java), `i01.halfSpeed()` before `rest()` in `sleepModeSleep()`, and hand-written easing loops in newer gestures (`gestures/explaining.py:19-60`). `sync()` can slave servos (i2Head eyes, `i2Head_syncing.py`).

## 5. Gestures

- **Authoring:** one `.py` per gesture, file name == function name, in `InMoov2/gestures/` (223 files + `InMoovApps/Rock_Paper_Scissors` (3) and `Kids_WordsGame`). Loaded by `InMoov2.loadGestures()` which `python.exec`s each file into the Jython global namespace and records `name()` (`InMoov2.java:883-918`). Gestures are Python 2.7 (Jython) and rely on globals created by MRL: `i01`, `i01_head_neck`, `i01_rightHand_index` (service names with dots replaced), `runtime`, `python`, `sleep()`.
- **Execution:** `i01.execGesture("hello()")` -> `python.evalAndWait` with `startedGesture/finishedGesture` bookkeeping and a warning if one is already running (`InMoov2.java:590-603, 2128-2136`); `stopGesture()` kills the Python thread. From speech: AIML `<oob><mrl><service>python</service><method>exec</method><param>hello()</param></mrl></oob>` -> `OobProcessor.toMsg` -> `programab.send(msg)` (`programab/handlers/oob/OobProcessor.java:21-58`); `_inmoovGestures.aiml` alone has 209 such tags. Gestures also call back into speech (`i01_chatBot.getResponse("ABOUT_1")` in `gestures/about.py`).
- **API surface** (`InMoov2.java:963-1055, 1738-1964`), all positions in input degrees, `None` = don't move:

```python
i01.moveHead(neck, rothead[, eyeX, eyeY, jaw, rollNeck])     # 2..6 args; moveHeadBlocking too
i01.moveEyes(eyeX, eyeY); i01.moveEyelids(l, r)
i01.moveArm("left"|"right", bicep, rotate, shoulder, omoplate)   # or moveLeftArm/moveRightArm
i01.moveHand(side, thumb, index, majeure, ringFinger, pinky[, wrist])
i01.moveTorso(topStom, midStom, lowStom); moveTorsoBlocking
i01.setHeadSpeed(rothead, neck[, eyeX, eyeY, jaw, rollNeck])  # NB arg order differs from moveHead
i01.setArmSpeed(side, bicep, rotate, shoulder, omoplate); setHandSpeed(side, 5 or 6); setTorsoSpeed(3)
i01.rest(); fullSpeed(); halfSpeed(); enable(); disable(); stop(); waitTargetPos()
i01.startedGesture(); i01.finishedGesture()      # finishedGesture waits for all targets
i01.speak(t); speakBlocking(t); setPredicate(k,v); getPredicate(k); getResponse(t); fire(event)
i01_head_neck.moveToBlocking(50); .setSpeed(90); .rest(); .getPos(); .sync(other)
```

Typical gesture (`gestures/hello.py`): set speeds, 4-5 keyframes of `moveHead/moveArm/moveHand` with `sleep(1)` between, `finishedGesture()`, then `relax()`. Everything is published through `publishMoveHead -> head.onMove` listeners (`InMoov2Config.java:549-554`), so Python could intercept moves.
- **Capture tooling:** `i01.captureGesture("name")` reads each part's current input positions and appends a `def name():` with `moveHead/moveArm/moveHand/moveTorso` lines to the Python tab (`InMoov2.java:373-429`, `InMoov2Head.getScript` at `InMoov2Head.java:180-197`); `gestures/captureGesture1.py` prints `moveTo` lines including i2Head servos; `ServoMixer` offers pose/gesture JSON recording and playback (`ServoMixer.java:649-870`); Kinect "copy gestures" via OpenNi.
- **Rough categorisation (by name):** head/eyes/face expressions ~35 (EyeMovements, lookleftside, tiltHeadAgree, shrug with i2Head face), hand/finger/object handling ~51 (handopen, grabthebottle, shakehand with ultrasonic presence check, juggle), arm ~13, system/utility ~62 (rest, relax, fullspeed, halfspeed, power_down, trackHumans, startkinect, yolo, ultraSonic, takePicture, printList, systemcheck, healthCheckSequence, display/close_image), social/performance ~60 (hello, about, story, sing, christmasCarols, daVinci, iloveyou, speakhindi, madebyfrench).

## 6. Behaviour / state

- **FSM** is the `fsm` peer configured at `InMoov2Config.java:377-393`: start `boot`; `boot -wake-> wake`, `wake -idle-> idle`, `wake -setup-> setup`, `setup -setup_done-> idle`, `idle -setup-> setup`, `idle -random-> random`, `random -idle-> idle`, `idle -sleep-> sleep`, `idle -power_down-> power_down`, `sleep -wake-> wake`, `sleep -power_down-> power_down`. `services/K_FiniteStateMachine.py` adds `idle -track-> isTracking`, `isTracking -stopTrack-> idle`. The README diagram's `telepresence`, `setup_end/paused` edges and `boot -> boot (!ready)` are **not in code** (only an `on_telepresence` print stub, `InMoov2.py:440`).
- **Dispatch:** `fsm.fire(event)` -> `publishStateChange` (`FiniteStateMachine.java:193-211`) -> `InMoov2.publishStateChange` sets predicates `<state>.start/.end` and `processMessage("onStateChange")` (`InMoov2.java:1661-1675`) -> `publishProcessMessage` -> `python.onPythonMessage` -> `onStateChange` -> `eval("on_<state>(name)")` (`InMoov2.py:63-129, 287-322`). **But** `processMessage` only forwards when `config.execScript` is true (`InMoov2.java:1424`), which is false by default, so today the state handlers in `InMoov2.py` are dormant and the real behaviour is the older `life/sleepMode.py` + AIML (`welcomeMessage()`, `sleepModeSleep()`, `sleepModeWakeUp()`, `wakeUpModeInsult()`).
- **Events driving transitions:** `wake` fired by `welcomeMessage()` and PIR (`onPirOn` -> `publishEvent WAKE` if `botState==sleeping`, `InMoov2.java:1209-1221`; Python `onPirOn` fires `wake`); `sleep` from the `sleepTimer` Clock (`sleepTimeoutMs=300000`, `life/sleepMode.py:11-14, 246-258`) or from `onHeartbeat` after 15 min idle (hard-coded 900000 ms, `InMoov2.py:561-568`); `track/stopTrack` from `trackHumans()`/`stopTrackHumans()`; `power_down` via `checkInactivity` (5 s task, `maxInactivityTimeSeconds=120`, `InMoov2.java:339-349, 431-446` -> `powerDown()` rests, purges tasks, disables, locks the ear grammar to "power up", calls Python `power_down`). `random` is never fired automatically despite `stateRandomInterval`/`stateIdleInterval` config comments (`InMoov2Config.java:133-145`).
- **Heartbeat:** `addTask(1000,"publishHeartbeat")` (1 s, ignoring `heartbeatInterval=3000`), optional NeoPixel flash (`InMoov2.java:1493-1498, 2138-2140`). **Health check:** `healthCheckActivated=false` default; `life/HealthCheck.py` reads `runtime.getBatteryLevel()` (the *host PC* battery) every 60 s and calls `i01.setBatteryLevel()`, which does not exist in `InMoov2.java` (only `Runtime.getBatteryLevel` at `Runtime.java:3666`). `errors` list is filled from the `log` service (`onErrors`, `InMoov2.java:1098`).
- **Random "life":** the `Random` peer with per-method ranges (`InMoov2Config.java:406-444`): e.g. `moveHead` every 3-8 s within neck 70-110/rothead 65-115; enabled in `on_random`, `enableRandomHead()` while speaking if `robotCanMoveHeadWhileSpeaking`, disabled on leaving state or `onEndSpeaking`.

## 7. Perception & interaction pipeline

- **Ear:** only two recognizers exist (`extends AbstractSpeechRecognizer`): `WebkitSpeechRecognition` (default, needs Chrome open) and `Sphinx`. `4_Ear.py` sets a locale-specific wake word, subscribes `publishRecognized`, and a `watchMicro` Clock re-arms listening; `mouth.publishStartSpeaking/EndSpeaking -> ear` mutes while talking (`InMoov2Config.java:581-584`). `unlockInsult="forgive me"` re-wakes after an insult lock.
- **Mouth:** MarySpeech default; alternatives `Polly, LocalSpeech, VoiceRss, IndianTts, NovelAI, RemoteSpeech, WebkitSpeechSynthesis`, swapped by `setSpeechType` which rewrites the peer YAML and restarts (`InMoov2.java:1917-1952`). `MouthControl` or `mouth.audioFile.publishPeak -> head.jaw.moveTo` animates the jaw.
- **Chatbot:** ProgramAB with one bot per locale (`peers/ProgramAB/{cn-ZH,de-DE,en-US,es-ES,fi-FI,fr-FR,hi-IN,it-IT,nl-NL,pl-PL,pt-PT,ru-RU,sl-SI,ta-TA,tr-TR,brain}`; en-US has 53 AIML files). Text flow: `ear.publishText -> chatBot.onText -> getResponse -> publishText -> htmlFilter -> mouth.onText` and `-> i01.onText` (lines 290-297, 557). Actions via `<oob><mrl>` as in §5. `publishEvent -> chatBot.getResponse("SYSTEM_EVENT …")` (line 537). Predicates are the shared blackboard: `configToPredicates()` mirrors every `InMoov2Config` field as `config.<field>`; `systemCheck()` sets `systemServoCount`, `systemAttachedServoCount`, `systemFreeMemory`, `system version`; PIR sets `i01.pir`.
- **Answering from local state today:** "how are you" is canned text (`personality.aiml:1844`) or `Well, <srai>BATTERY LEVEL</srai>` (`bot_profile.aiml:32`); `BATTERY LEVEL` -> oob `python exec batterylevel()` which speaks the global `batterieLevel` (`gestures/batterylevel.py`); time/date come from AIML `<date>` tags (`date.aiml`), while `canyougivemethetime` is a wrist-looking dance; ultrasonic distance via `ultrasonic("In centimeters…")` gestures; weather via OpenWeatherMap. So "state" answers are either AIML predicates or Python globals, with no unified robot-state model.
- **Tracking:** `Tracking` peers `cv/pan/tilt/pid/controller`; headTracking = `opencv` -> `rothead` (pan, kp 40) / `neck` (tilt, kp -40, inverted), eyeTracking = `eyeX/eyeY` (kp ±30) (`InMoov2Config.java:447-489`). `Tracking.enable()` adds CV filters, subscribes `publishClassification`, feeds bbox centre into `pid.compute` per frame, states SEARCHING/TRACKING/IDLE with `lostTrackingDelayMs=1000` (`Tracking.java:143-233`). `trackHumans()` fires FSM `track`, sets head to full speed, starts `headTracking`.
- **OakD/YOLO:** `OakD` service runs a depthai Python process through `py4j`; `mrl_callbacks.onNn` HTTP-posts classifications to `i01.publishClassification`; `InMoov2.py:onClassification` is a print stub. `gestures/yolo.py`, `darknet.py` are OpenCV-filter based.
- **LLM:** `LLM.java` is an OpenAI-compatible/Ollama client (`LLMConfig.type` "Ollama or OpenAI", `model=llama3`, `url=null`, streaming, `maxHistory=5`, `system` prompt with `{{…}}` inputs). `services/L_Llm.py` defaults the URL to `http://localhost:11434/api/generate`, installs a per-locale system prompt ("You are {{BotName}} a safe AI assistant… use *smile*, *sad*… to produce face expressions… {{Time}} {{Date}} {{UserName}} {{Predicates}} {{Properties}}") and feeds those inputs from ProgramAB predicates/properties. Wiring: `llm.publishText -> python.onFilterText` (`InMoov2Config.java:294`) — commit **d8a9519a2** changed the target from `i01.python` to `python` because Python is a *global* service, not a peer; `5_Mouth.py:onFilterText` strips `*expression*` tokens into face gestures, speaks the remainder and mirrors it to the chatbot UI. Hand-off ProgramAB -> LLM is gated by the `llm` predicate set in `i01_llm_start.py`. Commit da66323d8 added `VLM.java` (ollama4j, `llava`, `getResponseFromCamera(cvName, prompt)`), and `L_Llm.py:169-242` wires an `i01.llmImg` LLM to `opencv.publishImage` for image description.

## 8. Kinematics and 3D assets

- `InMoov2Arm.getDHRobotArm(name, side)` (`InMoov2Arm.java:39-90`) builds a 4-link DH chain: omoplate (d 0, r 40, θ -90°, α -90°, offset 90), shoulder (d ±80 by side, offset -45), rotate (d 280), bicep (r 280, offset -90), with comments "TODO specify this correctly", "this link is inverted :-/", "probably inverted?". Used by `InverseKinematics3D` (`InverseKinematics3D.java:301`) and `WebXR`. There is **no published, validated DH table, no URDF, and no mass/inertia data**.
- 3D: `JMonkeyEngine` loads `VinMoov5.j3o` (67 MB JME binary scene, `/Users/hewjoe/git/InMoov2/peers/JMonkeyEngine/assets/Models/VinMoov5.j3o`; converted from Blender via JME's BlenderLoader). The servo->node mapping with per-joint linear maps and rotation axes is in `InMoov2Config.java:313-375` (e.g. `head.neck` 0-180 -> 20..-20° about x; fingers multi-mapped to 3 segments). This is usable as a *reference* for joint axes and ranges but not as a sim asset; a URDF would have to be rebuilt from the original InMoov STL files, which are not in either repo.

## 9. Multi-language and UI

- Locales: 13 supported (`InMoov2.apply`, `InMoov2.java:284`), `setLocale` propagates to every local service (lines 1848-1869); bot per locale chosen from the OS locale (`InMoov2Config.java:276-288`); wake words, ear commands (`minimal/earCommands_<lang>.py`), LLM system prompts and MaryTTS voices are all per-locale but duplicated across three files. Java-side strings (`get("STARTINGMOUTH")` etc.) are legacy.
- **InMoov2 WebGui tab** (`InMoov2/peers/WebGui/app/service/views/InMoov2Gui.html`, 1254 lines; JS 380 lines): a body silhouette with clickable zones (brain, head, ear, mouth, arm, hand, torso, extra=Arduinos, sensor, battery, legs). Each panel: start/stop peer toggle, link to the peer's own tab, config toggles (`forceMicroOnIfSleeping`, `robotCanMoveHeadWhileSpeaking`, `openCVFaceRecognizerActivated`, `opencv.flip`), buttons that `execScript` items in `system/startScripts/` (LLM enable/disable, audio peak, face training, battery), speech-type selector, head/eye tracking on/off, a chat box (`getResponse`), gesture list (`execGesture`), config-set select/start/save/release/delete, "Reload InMoov2.py". Per-part panels (`InMoov2HeadGui` etc.) give sliders that `moveTo` each servo. The `Intro` tab is the landing page; "InMoovApps" are the Rock-Paper-Scissors and Kids-Words games loaded by `loadAppsScripts()`. Day-to-day the community uses: Intro -> InMoov2 tab -> start parts -> Servo tabs for limits -> Save Configuration, plus Python tab for custom scripts and the chatbot box.

## 10. Candid assessment

**Worth preserving as concepts**
- The peer tree with null-safe part groups and `runtime.isStarted()` guards — a partial robot (head only, one arm) genuinely works.
- Config-as-plan with one declarative file per device and per-robot calibration saved from a live session; `start.yml` naming the active set.
- Servo abstraction: input/output mapping with clip+invert, rest, speed in deg/s executed *in firmware* (smooth, host-jitter-free), blocking vs non-blocking moves, `waitTargetPos`, `sync`, autoDisable idle timeout.
- "Life" model: FSM states + heartbeat + system events narrated through the chatbot, PIR wake/sleep, Random micro-motion generator with per-joint ranges.
- Language -> action via `<oob>` tags, predicates as blackboard, and the LLM prompt injected with `{{Predicates}}`/`{{Time}}` and `*expression*` tokens driving face gestures.
- Gesture capture to code, gestures as readable scripts, `startedGesture/finishedGesture` mutual exclusion.

**Weaknesses**
- Behaviour is split across three generations (Java `InMoov2`, Jython `InMoov2.py` state handlers (dormant: `execScript=false`), and `life/*.py` Clocks + AIML), with dead paths (`setBatteryLevel`, `telepresence`, `MoveRandomize.py`, hand sensors commented out, `random` never auto-fired, heartbeat interval ignored).
- Jython 2.7 globals, `sleep()` choreography, one gesture at a time, no interruption/blending, no trajectory layer.
- No robot-state model: battery is the laptop's, "how am I" is canned, errors are a log list.
- Calibration is manual slider work with no overshoot/stall protection; servos snap on enable; `fullSpeed` is "jump".
- Config YAML is auto-generated and verbose; calibration is not separable from topology or behaviour; not VCS-friendly; `i01` naming is baked into Java, AIML, gestures and JME mappings.
- Speech recognition depends on Chrome; perception integrations (OakD via HTTP post, Kinect) are loosely glued.

**What the 4-zone builder would miss / gain** — gain: typed per-zone enable/disable with real power-domain awareness, offline-zone detection surfaced to behaviour, per-zone calibration files, ramped enable (read-back or slow approach), gesture guards generated automatically from available zones, Python 3 and a URDF-backed model. Miss (so must be re-provided): the one-click part start/stop UI, Servo tab sliders with limit visualisation and save, capture-gesture-to-code, AIML `SYSTEM_EVENT` narration, PIR sleep/wake, the random life generator, and the 223-gesture library (portable if the `moveHead/moveArm/moveHand/moveTorso/set*Speed` signatures are kept as a compatibility shim).

**Hard-coded hardware assumptions to make configurable**
1. Robot name `i01` and controller names `i01.left`/`i01.right` (`InMoov2ArmConfig.java:18-20`, `InMoov2HandConfig.java:22-24`, head/torso configs, AIML `<service>i01.leftArm</service>`, gesture globals `i01_*`, JME/WebXR/IK maps).
2. Arduino Mega + MrlComm as the only default controller; pin numbers 2-13, 22-29, D23, 64/63, NeoPixel pin 2 on `controller3`; both ultrasonic sensors on the same pins; head and torso on the *left* board, rollNeck/eyelids on the *right*.
3. Servo model: integer 0-180 degrees end-to-end (mapper, UI sliders 0-180, firmware `int` writes, 544-2400 µs), speed as deg/s with `null`/`-1` = instantaneous, idle timeout 3 s, `clip=true`.
4. 16-pixel NeoPixel ring and GroG's matrix pixel indices in `InMoov2.py` (`setPixel(130…141)`).
5. Finger sensors on A0-A4 with threshold 500; Leap/Kinect/OakD as specific services.
6. Chrome-based ear; MaryTTS "Mark" voice; locale list duplicated in `InMoov2.java`, `InMoov2Config.java`, `4_Ear.py`, `L_Llm.py`.
7. Timings: heartbeat 1 s, sleep after 15 min idle, inactivity power-down 120 s, PIR sleep 5 min, tracking timeout 10 s, PID gains ±40/±30.
8. Paths: `data/config`, `data/InMoov2`, `resource/InMoov2/...`, `start.yml`, OakD posting to `localhost:8888`, Ollama at `localhost:11434`.
9. i2Head v2 face servos exist only as names (no pins/limits), and the JME model is a 67 MB opaque `.j3o` tied to node names.
