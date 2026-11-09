# 02. Current State: MrlComm Firmware and Serial Protocol

Research session 1 of the MyRobotLab replacement project. Date: 2026-10-17.
Source of truth: the live in-tree firmware at `/Users/hewjoe/git/myrobotlab/src/main/resources/resource/Arduino/MrlComm/` (protocol version 68) plus the Java side under `src/main/java/org/myrobotlab/arduino/` and `service/Arduino.java`. The standalone `/Users/hewjoe/git/mrlcomm` repo is a 2016 snapshot at version 43 and is historical only. Headline claims were spot-checked by hand (no CRC usage, 3 s ack timeout, the dead heartbeat field).

## What MrlComm actually is

MrlComm is not a message bus. It is a generic Arduino firmware plus a host-to-MCU serial protocol: the host (Java) dynamically attaches logical devices (servo, I2C bus, ultrasonic, NeoPixel, encoder, serial relay) to pins over the link, and the MCU runs them in its main loop. MyRobotLab's actual "message bus" is the in-process Java pub/sub described in document 01. The replacement needs to decide both layers separately: a host-side bus and an MCU protocol.

## Key takeaways for the replacement

1. **Single schema, generated both ends, plus a wire-exact emulator.** `arduinoMsgs.schema` generates the C++ codec, the Java codec and the Java `VirtualArduino`. This is the best idea in MrlComm and the replacement should keep it (schema-first protocol with a host-side simulator).
2. **Dynamic attach without reflashing** is the second best idea: one firmware image per board class, devices created at runtime.
3. **Velocity-limited moves execute on the MCU**, so host jitter does not affect servo smoothness. Keep this, and add proper trapezoidal profiles and per-servo pulse-width calibration.
4. **No integrity, no ordering, no flow control worth the name.** Framing is `0xAA | size | method | params`, 64 byte max, no CRC, no sequence numbers, resync by hunting for the next `0xAA`. Acks are stop-and-wait with a 3 s timeout per message behind a per-board lock, so a 20-servo gesture is 20 sequential round trips.
5. **The MCU heartbeat is dead code.** `MrlComm::lastHeartbeatUpdate` is only ever set in `softReset()`; the field the parser updates lives on a different object. No fail-safe exists if the host dies: servos hold their last pulse forever.
6. **AVR only, 115200 baud, flashed with a hand-installed Arduino IDE 1.6.** No Teensy, ESP32, RP2040 or SAMD support; `arduino-cli` is not used; the ESP8266 WebSocket transport has hard-coded Wi-Fi credentials and is unmaintained.
7. **Two sources of truth for servo position.** The MCU publishes started/stopped events with its own position; Java discards that and reports its own `TimeEncoder` estimate.
8. **Memory-unsafe paths exist**: null dereference on unknown device id, leak on duplicate id, unbounded `Msg::add` into a 64 byte buffer, divide-by-zero in board info.
9. **Servo calibration below degrees does not exist.** Java maps degrees to 544-2400 µs with one fixed formula; there is no per-servo microsecond range, no current sensing, no stall detection.
10. **The InMoov pin map is recoverable** from the Java config defaults (table in section 5 of the detailed report) and should be carried into the new platform's robot definition as the starting point.

## What a modern MCU layer should change

- Length plus CRC framing (COBS or SLIP style) with sequence ids; pipelined commands with optional per-message acks; fire-and-forget for moves.
- Host heartbeat with a configurable MCU fail-safe (hold, relax, or go-to-rest).
- Fixed-rate control tick (around 1 kHz) with a static device pool, non-blocking sensors, TX ring buffer instead of blocking `flush()`.
- Per-servo min/max microseconds, trapezoidal velocity and acceleration, timestamped position feedback, group moves with a shared start time so multi-board gestures are synchronised.
- Capability negotiation (version plus feature bitmap) and stable message ids instead of schema line order.
- Modern MCU targets (Teensy 4.x, RP2040, ESP32) with native USB CDC, or PCA9685 over I2C from the Pi with the MCU reserved for sensors; reproducible flashing via `arduino-cli` or PlatformIO.

---

# Detailed report (agent-produced, hand spot-checked)


Scope: the live in-tree firmware at `src/main/resources/resource/Arduino/MrlComm/` (MRLCOMM_VERSION 68), the Java side in `src/main/java/org/myrobotlab/arduino/` and `service/Arduino.java`, the virtual emulator, and the InMoov2 Nervo-board wiring. All paths below are relative to `/Users/hewjoe/git/myrobotlab/` unless absolute. Firmware was last substantively changed 2021-2022 (NeoPixel rewrite, Nano size trimming); last commit touching it is 2023-11-25 (`git log -- src/main/resources/resource/Arduino/MrlComm`). The standalone repo `/Users/hewjoe/git/mrlcomm` is a 2016 snapshot at version 43 and is strictly historical (see section 9).

## 1. Protocol

**Framing.** `MAGIC(0xAA=170) | SIZE | METHOD | PARAM...`. SIZE counts METHOD plus params (not MAGIC/SIZE). `MAX_MSG_SIZE 64` (`MrlComm/ArduinoMsgCodec.h:12-14`). MCU parser: `Msg::readMsg()` (`Msg.cpp:744-786`) reads all available bytes but returns after the first complete frame; a non-magic first byte triggers `publishError("error serial")`, a SIZE > 64 silently resets. Java parser: `Msg.onBytes()` (`arduino/Msg.java:2474-2585`) resets on bad magic, SIZE > 64, or unknown method id, and counts errors. Java refuses to send any frame whose total length exceeds 64 (`Msg.java:2663-2669`).

**No checksum, no CRC, no sequence numbers.** `serial/CRC.java` exists but Msg never uses it. Resync relies purely on finding the next 0xAA, and 0xAA can legitimately occur inside payloads (e.g. a b16 of 2730 = 0x0AAA), so a dropped byte can produce one or more mis-parsed frames before recovery.

**Byte order / types.** Big-endian for b16/b32/bu32 (`Msg.cpp:689-732`). Schema types: byte, bool, b16 (int16), b32, bu32, f32, `str` and `[]` (both length-prefixed with a single byte, `Msg.cpp:792-795`). f32 is written byte-reversed on the MCU (`writef32`, `Msg.cpp:817-827`) and read by raw `memcpy` (`f32()`, `Msg.cpp:716-723`), i.e. the PC-to-MCU direction assumes the Java side writes AVR little-endian, which the generated Java `appendMessagef32` does; echo is the only user. Note `Msg::writebool` is inverted (writes 0 for true, `Msg.cpp:797-803`) but no MCU-to-PC message carries a bool, so it is dead.

**Catalogue (59 method ids, `ArduinoMsgCodec.h:28-145`; `>` = PC to MCU, `<` = MCU to PC):**

| Group | Messages |
|---|---|
| System/board | `> getBoardInfo(2)`, `< publishBoardInfo(3)/version/boardType/b16 microsPerLoop/b16 sram/activePins/[] deviceSummary`, `< publishMRLCommError(1)/str`, `> setDebug(5)`, `> setSerialRate(6)` (no-op, `MrlComm.cpp:447-450`), `> softReset(7)`, `> enableAck(8)`, `< publishAck(9)/function`, `> echo(10)`/`< publishEcho(11)`, `> customMsg(12)`/`< publishCustomMsg(13)`, `< publishDebug(31)/str`, `> setAref(51)/b16`, `< publishMrlCommBegin(58)/version`, `> deviceDetach(14)/deviceId` |
| Pins | `> enablePin(4)/address/type/b16 rate`, `> disablePin(28)`, `> disablePins(29)`, `> analogWrite(26)/pin/value`, `> digitalWrite(27)/pin/value`, `> pinMode(30)/pin/mode`, `< publishPinArray(32)/[] (addr,b16 value)*`, `> setTrigger(33)` and `> setDebounce(34)` (both "not impl", `MrlComm.cpp:452-464`) |
| Servo | `> servoAttach(35)/deviceId/pin/b16 initPos/b16 initVelocity/str name`, `> servoAttachPin(36)`, `> servoDetachPin(37)`, `> servoSetVelocity(38)/b16`, `> servoSweepStart(39)/min/max/step`, `> servoSweepStop(40)`, `> servoMoveToMicroseconds(41)/b16`, `> servoSetAcceleration(42)/b16`, `> servoStop(59)`, `< publishServoEvent(43)/deviceId/eventType/b16 currentPos/b16 targetPos` |
| I2C | `> i2cBusAttach(15)/deviceId/i2cBus`, `> i2cRead(16)/deviceId/addr/size`, `> i2cWrite(17)/deviceId/addr/[]`, `> i2cWriteRead(18)/deviceId/addr/readSize/writeValue`, `< publishI2cData(19)/deviceId/[]` |
| Ultrasonic | `> ultrasonicSensorAttach(47)/deviceId/trig/echo`, `> ...StartRanging(48)`, `> ...StopRanging(49)`, `< publishUltrasonicSensorData(50)/deviceId/b16 echoTime` (actually cm, `MrlUltrasonicSensor.cpp:36-39`) |
| NeoPixel | `> neoPixelAttach(20)/deviceId/pin/b16 numPixels/depth`, `> neoPixelSetAnimation(21)/.../b32 wait_ms`, `> neoPixelWriteMatrix(22)/[]`, `> neoPixelFill(23)/b16 address/b16 count/r/g/b/w`, `> neoPixelSetBrightness(24)`, `> neoPixelClear(25)` |
| Motor/Stepper | `> motorAttach(52)/deviceId/type/[] pins`, `> motorMove(53)`, `> motorMoveTo(54)` -- all `FIXME - implement` stubs (`MrlComm.cpp:578-594`). No stepper messages at all. |
| Encoder | `> encoderAttach(55)/deviceId/type/pin` (0=AMT203 SPI, 1=AS5048A SPI), `> setZeroPoint(56)`, `< publishEncoderData(57)/deviceId/b16 position` |
| Serial relay | `> serialAttach(44)/deviceId/relayPin` (relayPin = Serial0..3 index), `> serialRelay(45)/deviceId/[]`, `< publishSerialData(46)/deviceId/[]` (Mega only, `MrlSerialRelay.cpp:20-30`) |

**Definition and code generation.** The single source is `src/main/resources/resource/Arduino/generate/arduinoMsgs.schema` (lines like `> servoMoveToMicroseconds/deviceId/b16 target`); method ids are assigned by line order, so inserting a line renumbers everything after it (the schema's last line notes `servoStop` was "added to the end for less compatibility impact"). `arduino/ArduinoMsgGenerator.java` (hard-coded `MRLCOMM_VERSION = 68` at line 29) merges the schema with templates in `generate/` to emit `ArduinoMsgCodec.h`, `Msg.h`, `Msg.cpp`, the `<generatedCallBacks>` block in `MrlComm.h:84-171`, `arduino/Msg.java` (PC side: encoders for `>` and a decoder switch for `<`), and `arduino/VirtualMsg.java` (the mirror image, used by the emulator). `pinMode/digitalWrite/analogWrite` are declared as "keywords" (`ArduinoMsgGenerator.java:49-51`) so the generated switch calls the Arduino API directly instead of a MrlComm callback (`Msg.cpp:460-491`).

**Version negotiation.** None, only detection. On boot the MCU writes 64 bytes of ASCII filler ("MRLComm Reset. ...") to help the PC resync, then `publishMrlCommBegin(68)` (`MrlComm.ino:97-105`). `publishBoardInfo` also carries the version every second. `Arduino.connect()` waits up to 4.5 s for a BoardInfo and then only logs an error on mismatch (`service/Arduino.java:608-629`); `isConnected()` just requires any non-null version (`Arduino.java:1357-1361`). Java ignores every MCU frame until it has seen `PUBLISH_MRL_COMM_BEGIN` once (`clearToSend`, `Msg.java:2520-2537` and `285-295`), so a board that was already running when the port opened must be reset by DTR (JSSC does this on open) or it is never heard.

**Ack / flow control.** Stop-and-wait. The MCU acks every command with `publishAck(method)` after executing it (`MrlComm.cpp:147-155`, default on). Every generated Java send method is `synchronized`, and `sendMessage` waits for any pending ack before writing, marks pending, writes, then waits again (`Msg.java:2663-2692`). `ACK_TIMEOUT = 3000 ms` (`Msg.java:69`); on timeout `Arduino.ackTimeout()` only logs ("TODO: consider resetting the com port", `Arduino.java:2232-2234`), and the pending flag is left set, so a wedged board costs the calling thread up to 6 s per message. Because the lock is per Arduino service, 20 servo moves to one board are 20 sequential round trips.

**Heartbeat (effectively absent).** The schema says "getBoardInfo is used as heartbeat" (`arduinoMsgs.schema:44`). On the MCU, `MrlComm::update()` fires `onDisconnect()` when `now - lastHeartbeatUpdate > 1000` and then sets `heartbeatEnabled = false` permanently (`MrlComm.cpp:631-637`). But `MrlComm::lastHeartbeatUpdate` is only ever assigned in `softReset()` (`MrlComm.cpp:515`); `Msg::processCommand` updates a *different* field of the same name on the `Msg` object (`Msg.h:58`, `Msg.cpp:681`). Net effect: one spurious `onDisconnect()` about 1 s after boot, then no link-loss detection ever. All `Device::onDisconnect()` implementations are empty anyway (`Device.h:34`), so servos hold their last pulse when the host dies. On the Java side the `BoardInfoPoller` thread exists but its `start()` is commented out (`Arduino.java:831-873`); instead the MCU pushes `publishBoardInfo` unsolicited every 1000 ms (`boardInfoEnabled = true`, `MrlComm.h:57`, `MrlComm.cpp:639-643`) and no message can turn it off.

**Reset detection.** A second `publishMrlCommBegin` after connect is treated as a board reset: Java logs "arduino has reset - does it have a separate power supply?" and calls `sync()`, which re-sends every attach and enablePin (`Arduino.java:2237-2256`, `643-668`).

**Publishing cadence and latency.** Pin polling: each enabled pin has its own `rate` in Hz, `rate == 0` means every loop; all pins due in a given loop are packed into one `publishPinArray` (3 bytes per pin, `MrlComm.cpp:645-687`). `Msg::add()` has no bounds check against the 64-byte `sendBuffer` (`Msg.cpp:684-701`), so more than ~20 pins due in the same loop overruns it. Every `publish*` ends with `serial->flush()` (`Msg.cpp:156`, `848-850`), which on AVR blocks until the TX buffer drains: a 64-byte frame at 115200 8N1 stalls the loop ~5.5 ms, so pin streaming at rate 0 makes the loop serial-bound and jitters servo stepping. Board info: 1 Hz. Servo events: STARTED on every move command, STOPPED on arrival. Ultrasonic: every loop while ranging, published only on change, but `NewPing::ping_cm()` busy-waits for the echo (up to ~30 ms at the 500 cm max, `NewPing.cpp:50-71, 144-181`). Encoders: every 10 ms (`MrlAmt203Encoder.cpp:13-14`). Baud is fixed at 115200 (`MrlComm.ino:89`); `setSerialRate` just logs. Command latency when idle is sub-millisecond on the wire plus one loop (tens to hundreds of microseconds on a Mega, reported as `microsPerLoop` in BoardInfo), plus the ack round trip.

## 2. Device model on the MCU

`Device` (`Device.h:18-38`) has `id`, `type`, `state`, a `Msg*`, and virtual `update()` / `onDisconnect()`. Concrete devices actually compiled: `MrlServo`, `MrlI2CBus`, `MrlUltrasonicSensor`, `MrlNeopixel`, `MrlSerialRelay`, `MrlAmt203Encoder`, `MrlAs5048AEncoder` (includes at `MrlComm.cpp:1-13`). `MrlMotor.h`, `MrlStepper.h`, `MrlPulse.h` are dead: never included, and they call a one-argument `Device(type)` constructor that does not exist (`MrlMotor.h:12`, `MrlStepper.h:11`, `MrlPulse.h:13`). Motors are driven from Java with raw `analogWrite/digitalWrite` instead (`Arduino.java:1395-1407`).

**Device ids** are allocated in Java: `nextDeviceId` is a per-Arduino-service counter starting at 0, incremented on every attach and never reused (`Arduino.java:176, 313-326`); the id travels in every attach message and the MCU stores it. Ids are bytes, so 255 lifetime attaches per connection. `MrlComm::addDevice` walks the list and, if the id already exists, publishes "device already exists" but the freshly `new`ed object is still returned and used, leaking it (`MrlComm.cpp:90-115`). `getDevice()` returns NULL with an error and every caller immediately dereferences the result (`MrlComm.cpp:63-79`, e.g. `:319`, `:394`), which crashes the AVR on a stale id.

**Storage** is the ivanseidel `LinkedList<Device*>` and `LinkedList<Pin*>` with heap-allocated nodes and heap-allocated devices (`MrlComm.h:38-42`); detach `delete`s and unlinks (`MrlComm.cpp:242-257`); `softReset` frees everything (`:498-522`). On a 2 KB Uno / 8 KB Mega this is workable for a few dozen devices but fragmentation-prone. `getFreeRam()` is AVR-specific (`__brkval`, `MrlComm.cpp:41-52`). The 2021-08-07 commit "getting sketch size to be small enough to run on the arduino nano" shows flash is tight because NeoPixel, NewPing, Servo, Wire and SPI are all always linked.

**Main loop** (`MrlComm.ino:113-130`): `readMsg()` (at most one command per loop) -> `processCommand()` -> ack -> `updateDevices()`, which runs `MrlComm::update()` (heartbeat, board info, pin polling) then each device's `update()` (`MrlComm.cpp:124-138`). There is no scheduler and no fixed tick; everything runs as fast as the loop spins. `publishBoardInfo` computes `(now - last)/loopCount` and resets `loopCount` to 0; a `getBoardInfo` request processed right after the periodic publish divides by zero (`MrlComm.cpp:699-711`). Servo count is bounded only by the Arduino `Servo` library (12 per timer: 12 on Uno/Nano, 48 on Mega) and RAM; MrlComm imposes no limit.

## 3. Servo support in detail

**Java mapping.** `Servo.moveTo(deg)` clips to the mapper input range, runs the `MapperLinear` (`minIn/maxIn -> minOut/maxOut`, `inverted`, `clip`; `ServoConfig.java:20-25`), and broadcasts a single `ServoMove(name, inputPos, outputPos)` (`service/Servo.java:55-121`). `Arduino.onServoMoveTo` converts output degrees to microseconds with `degreeToMicroseconds(d) = round(d * (2400-544)/180 + 544)` (`abstracts/AbstractMicrocontroller.java:74-76`) and sends `servoMoveToMicroseconds` (`Arduino.java:1954-1970`). So the MCU always receives 544..2400 us for 0..180 deg; there is no per-servo pulse-width calibration below the degree mapper, and `onServoWriteMicroseconds` is the only way to send raw us (`Arduino.java:2005-2014`).

**Attach / enable / disable.** `attachServoControl` allocates the id and sends `servoAttach(id, pin, restUs, speed, name)` followed by `servoAttachPin(id, pin)` (`Arduino.java:440-464`). On the MCU `MrlServo::attach` pre-loads `writeMicroseconds(initPos)` before the pin is attached so the first pulse is the rest position (`MrlServo.cpp:28-40`); `attachPin/detachPin` are the Arduino `Servo.attach/detach` (PWM on/off, `:43-51`). Java `enable()/disable()` map to exactly those two messages (`Arduino.java:1924-1944`). **autoDisable is purely Java**: `AbstractServo` schedules a one-shot `disable` after `idleTimeout` (default 3000 ms) following each move (`abstracts/AbstractServo.java:105-110, 345-347, 420-424`; `Servo.java:76-89`). Nothing on the MCU times out.

**Speed control executes on the MCU.** `AbstractServo` documents that Arduino/MrlComm "provide their own speed control", so it publishes one move rather than a TimeEncoder trajectory (`AbstractServo.java:196-207`). Speed in deg/s goes via `servoSetVelocity(id, b16)`; `-1` = unlimited (`Arduino.java:1974-1997`). `MrlServo::update()` (`MrlServo.cpp:54-121`) advances `currentPosUs` by `velocity * dt` every loop, converting deg/s to us/s with `map(v, 0,180, 544,2400) - 544` whenever the target is > 500 (always, since Java sends us); it clamps at the target, writes `writeMicroseconds((int)currentPosUs)` only when the integer value changes, and publishes `SERVO_EVENT_STOPPED` on arrival. `moveToMicroseconds` publishes `SERVO_EVENT_STARTED` immediately (`:123-132`). `servoStop` halts in place (`:144-148`). Acceleration (`setAcceleration`) exists but the formula `_velocity *= accel * t^2 / 10` is dimensionally odd (`:62-68`) and the Java `ServoController` interface has no acceleration method (`service/interfaces/ServoController.java:45-108`), so it is never sent. Sweep: `servoSweepStart/min/max/step` carries min and max as single bytes (`arduinoMsgs.schema:113`) while `MrlServo` treats them as microsecond targets (`:134-142`), so MCU-side sweep is unusable; Java implements sweep itself.

**Events back to Java.** `Arduino.publishServoEvent` turns STARTED/STOPPED into `publishServoStarted/Stopped(name, pos)` but reports the *Java* `getCurrentOutputPos()`, not the MCU's `currentPos` (`Arduino.java:1824-1841`). Meanwhile `TimeEncoder` runs its own estimated trajectory in Java and also broadcasts started/stopped and encoder data at 200 ms samples (`sensor/TimeEncoder.java:47, 136-184`), so there are two independent, unsynchronised notions of "where the servo is".

**Limits.** Degrees 0-180 by convention of the mapper; us is a signed b16 and the MCU does not clamp, but the Arduino library clamps to 544-2400 on `attach(pin)`. Positional resolution is 1 us (about 0.1 deg).

## 4. Boards, detection, upload, transports

Board id is a compile-time macro chain (`ArduinoMsgCodec.h:152-171`): Mega2560/ADK -> 1, Uno -> 2, Nano -> 4, Pro Mini -> 5, anything else 0 (the MEGA_ADK=3 branch is unreachable because ADK is matched first). Java derives the pin table from the reported type: "mega" -> 70 pins (D0-D53, A0-A15 as addresses 54-69, PWM 2-13), otherwise 20 (Nano 22) (`Arduino.java:1073-1181`). ESP8266 has `#ifdef` support for a WebSocket transport (`MrlComm.ino:55-71, 85-87`; `MrlWS.cpp`) with hard-coded `"SSID","PASS"` (`MrlWS.cpp:22`) and a text "byte/byte/" encoding; it is unmaintained. There is no ESP32, Teensy, SAMD or RP2040 support (AVR-only `getFreeRam`, board id 0, `Serial1-3` relay only on Mega, `MrlSerialRelay.cpp:20-30`).

Firmware upload: `arduino/ArduinoUtils.uploadSketch` shells out to a user-installed Arduino IDE 1.6.x command line (`arduino --upload --board arduino:avr:mega:cpu=atmega2560 --port ...`), default path `C:\Program Files (x86)\Arduino\` (`ArduinoUtils.java:22, 58-100`). Nothing is bundled and arduino-cli is not used. `Arduino.getZippedMrlComm()` zips the sketch folder for manual IDE upload (`Arduino.java:1525-1545`); `boards.txt` is only used to populate a board dropdown (`:935-996`).

Transports (`service/Serial.java`): JSSC hardware ports (`serial/PortJSSC.java`, USB CDC/FTDI, RX via JSSC event thread, exceptions swallowed at `:222-224`), `tcp://host:port` raw sockets (`Serial.java:421-430, 540-558`), and in-process `PortQueue` null-modem pairs for the virtual board (`:561-575`). The "Android bluetooth" constant is a placeholder string (`:79`). No automatic reconnect on port loss anywhere.

## 5. InMoov2 Nervo-board mapping

MRL models one `Arduino` service per physical Mega. `InMoov2Config` declares four Arduino peers: `left`, `right`, `controller3`, `controller4` (`service/config/InMoov2Config.java:175-176, 187, 203`); ports are `null` until the user sets them (`ArduinoConfig.port`). Sub-configs hard-code the controller name `i01.left` / `i01.right` (flagged FIXME, `InMoov2ArmConfig.java:17-21`, `InMoov2HandConfig.java:21-25`). Default pin map (controller -> pin, from the `*Config.java` defaults):

| Zone | Servo | Board | Pin | Rest | Speed deg/s | minIn-maxIn |
|---|---|---|---|---|---|---|
| Head | jaw | left | 26 | 10 | 500 | 0-180 |
| Head | eyeX / eyeY | left | 22 / 24 | 90 | unlimited | 0-180 |
| Head | rothead / neck | left | 13 / 12 | 90 | 45 | 0-180 |
| Head | rollNeck | right | 12 | 90 | 45 | 0-180 |
| Head | eyelidLeft / eyelidRight | right | 24 / 22 | 0 | 50 | 0-180 |
| Torso | topStom / midStom / lowStom | left | 27 / 28 / 29 | 90 | 20 | 0-180 |
| Arm (each side) | omoplate / shoulder / rotate / bicep | that side | 11 / 10 / 9 / 8 | 10/30/90/0 | 45 | 10-80, 0-180, 40-180, 0-90 |
| Hand (each side) | thumb / index / majeure / ringFinger / pinky / wrist | that side | 2 / 3 / 4 / 5 / 6 / 7 | 0 | 45 | 0-180 |
| Misc | PIR | left | D23 | | | |
| Misc | NeoPixel | controller3 | 2 | | | |

Sources: `InMoov2HeadConfig.java:42-170`, `InMoov2TorsoConfig.java:17-60`, `InMoov2ArmConfig.java:24-83`, `InMoov2HandConfig.java:30-121`, `InMoov2Config.java:400-401, 492-494`. All servos default `autoDisable = true`, `idleTimeout = 3000`. The `/Users/hewjoe/git/InMoov2` repo contains no Arduino YAML; its only board-related script is `services/8_NervoBoardRelay.py`, which starts `Relay` services on a configurable Arduino pin to switch Nervo-board servo power. Note there is no cross-board synchronisation: a gesture spanning left and right arms is two independent stop-and-wait serial sessions.

## 6. Virtual / emulation

`service/VirtualArduino.java` runs a hand-ported Java transliteration of the firmware (`arduino/virtual/MrlComm.java`, `MrlCommIno.java`, `MrlServo.java`, etc.) on an `InoScriptRunner` thread that calls `ino.loop()` with a 1 ms sleep (`VirtualArduino.java:68-130`), connected through a `PortQueue` pair (`port` <-> `port.UART`). The MCU-side codec is the generated `VirtualMsg.java`, so framing, acks, `publishMrlCommBegin`, 1 Hz board info and device ids are wire-exact. `Arduino.connect` auto-starts it when the service is virtual (`Arduino.java:571-576`). Fidelity gaps: `analogRead` returns random 0-1024, `digitalRead` random with a change every 20 loops (`virtual/MrlComm.java:244, 310-320`); `digitalWrite/pinMode` are stubs; I2C, NeoPixel and ultrasonic are mostly stubs; `readBlocking` returns 0 (`VirtualArduino.java:277-282`); the servo port keeps the acceleration quirk and has a wrong `map()` denominator (`virtual/MrlServo.java:195-197`); it sends five BoardInfos at begin where real firmware sends none (`virtual/MrlComm.java:270-275`). It runs with no hardware and is used by `ArduinoTest`, `VirtualArduinoTest`, `Adafruit16CServoDriverTest`, `HarryTest` (`src/test/java/org/myrobotlab/service/`), e.g. asserting `mrlservo.targetPosUs == Arduino.degreeToMicroseconds(30)` (`ArduinoTest.java:305`). The stale repo also has a skeleton native C++ emulator (`/Users/hewjoe/git/mrlcomm/virtual/Emulator.cpp`, `Arduino.h`, `Servo.cpp`) that was abandoned.

## 7. Known weaknesses (with evidence)

1. No integrity or ordering on the wire; resync-by-magic can mis-parse (section 1).
2. Stop-and-wait acks with 3 s timeouts on a per-service lock; `ackTimeout` is a log line; the calling service thread (e.g. the Servo service) blocks (`Msg.java:2784-2803`, `Arduino.java:2232`).
3. MCU heartbeat is dead code due to the duplicated `lastHeartbeatUpdate` field; no fail-safe on host loss (`MrlComm.cpp:631-637, 515`; `Msg.cpp:681`).
4. NULL dereference on unknown device id; leak on duplicate id (`MrlComm.cpp:63-79, 90-115`).
5. Unbounded `Msg::add` into a 64-byte send buffer (`Msg.cpp:684-701`); `MrlSerialRelay::update` can build a 67-byte frame that the PC then discards (`MrlSerialRelay.cpp:42-52`, `Msg.java:2499`).
6. Blocking `Serial.flush()` after every publish and blocking `NewPing` ranging jitter the servo ramp (`Msg.cpp:848`, `NewPing.cpp:50-71`).
7. Divide-by-zero / zero-length VLA in `publishBoardInfo` (`MrlComm.cpp:699-711`).
8. Schema inconsistencies: sweep min/max bytes vs microseconds; `setTrigger/setDebounce/motor*` unimplemented; `setSerialRate` no-op; `writebool` inverted.
9. Version mismatch is advisory only; `isConnected()` is true regardless (`Arduino.java:617-629, 1357-1361`).
10. No reconnect: JSSC errors are swallowed; `publishMrlCommBegin` re-sync only works if the port stays open, and `sync()` re-sends `servoAttach` with the current target so servos may jump.
11. Two sources of servo position truth (MCU events vs Java `TimeEncoder`), and MCU `currentPos` is discarded (`Arduino.java:1824-1841`).
12. Heap `LinkedList` on 2 KB SRAM; AVR-only code paths; Nano flash already at the limit; upload depends on a Windows-path IDE 1.6 install.
13. Firmware ids/types are regenerated by line order of the schema; any insertion breaks compatibility, which is why the version number exists but there is no capability negotiation.

## 8. Candid assessment

**What MrlComm gets right and a replacement must keep:**
- Dynamic device attach/detach over the link without reflashing; one generic firmware image per board class.
- A single schema that generates both ends of the codec *and* a wire-exact emulator, so tests run with no hardware.
- Velocity-limited servo moves executed on the MCU (one command per move, deterministic stepping, start/stop events), and pre-loading the rest pulse before enabling PWM.
- Generic pin I/O with per-pin poll rates batched into one frame, plus cheap 1 Hz telemetry (version, board type, loop time, free RAM, attached device ids) that doubles as liveness.
- Clean separation of "controller" (one service per board) from "device" (servo, sensor) with per-board id spaces; this maps directly onto InMoov's left/right/torso Nervo layout.

**What a modern design should change:**
- Framing with length + CRC (COBS or SLIP style) and sequence ids; allow pipelining with per-message acks or ack-less fire-and-forget for moves, so a 20-servo gesture is one burst, not 20 round trips.
- A real watchdog: host heartbeat with a configurable fail-safe action (hold, relax, go-to-rest) on the MCU.
- Fixed-rate control tick (e.g. 1 kHz) with a static device pool instead of heap lists; non-blocking sensors; TX ring buffer instead of `flush()`.
- Per-servo min/max microsecond calibration, proper trapezoidal velocity/acceleration profiles, and timestamped position feedback so Java has one source of truth; optionally group/synchronised moves across multiple boards (a start-time or barrier message), which InMoov needs and MrlComm cannot do.
- Capability negotiation (version + feature bitmap) instead of a bare version byte; stable ids rather than schema line order.
- Target a modern MCU (Teensy 4.x, RP2040, ESP32) with native USB CDC at multi-Mbit rates, or move servo PWM to PCA9685 over I2C (MRL already has `MrlI2cBus` and an `Adafruit16CServoDriver` service that runs through it) and keep the MCU for sensors.
- Reproducible flashing via arduino-cli/PlatformIO bundled or scripted, not a hand-installed IDE 1.6.

## 9. Stale standalone repo vs live tree

`/Users/hewjoe/git/mrlcomm` is MRLCOMM_VERSION 43 (`MrlComm.h:7`), last commit 2016-11-27 ("worky yay!"). Differences from the live v68: different id numbering with messages since removed (`ENABLE_BOARD_STATUS`, `ENABLE_HEARTBEAT/HEARTBEAT/PUBLISH_HEARTBEAT`, `CONTROLLER_ATTACH`, `PUBLISH_ATTACHED_DEVICE`, `PUBLISH_BOARD_STATUS`, `SERVO_ENABLE_PWM/DISABLE_PWM`, `SERVO_SET_MAX_VELOCITY`, `SERVO_WRITE` in degrees, `SERVO_WRITE_MICROSECONDS`); servos driven with `servo->write(degrees)` (`mrlcomm/MrlServo.cpp:28, 69`) rather than microseconds; device type constants lived in `Device.h` with different values (SERVO=7 vs 5 today); no encoders, `setAref`, `servoStop`, NeoPixel fill/brightness/clear, or `publishMrlCommBegin`; an Eclipse CDT project and the native emulator stub. Treat it as history only; the in-tree copy under `src/main/resources/resource/Arduino/MrlComm/` is the one MRL ships and tests against.
