# 01. Current State: MyRobotLab Core Framework

Research session 1 of the MyRobotLab replacement project. Date: 2026-10-17.
Source of truth: `/Users/hewjoe/git/myrobotlab`, branch `develop`, HEAD `c86c28975`. Every claim below cites a file path and, where useful, line numbers in that checkout. The detailed report in the second half was produced by a code-reading agent and its headline claims were spot-checked by hand (dead `isAuthorized`, hard-coded `user=root&pwd=pwd`, `execScript=false`, Jython 2.7.2, 769 FIXMEs).

## Project health (from git history)

| Signal | Value |
|---|---|
| Commits per year | 2019: 1,916 · 2020: 2,012 · 2021: 864 · 2022: 992 · 2023: 481 · 2024: 215 · 2025: 42 · 2026 (to Oct): 2 |
| Active authors, last 3 years | GroG (227 commits across two handles), supertick / Kevin Watters (100), Gaël Langevin (24) |
| Java level | Java 11 source/target (`pom.xml:93-94`) |
| Maven dependencies | 149 `<dependency>` entries, six repositories including a MyRobotLab-hosted S3 "artifactory" |
| Last commits | 2026-08-08 (delete an image), 2026-06-15 (VLM service: Ollama + llava describes an OpenCV frame), 2025-11 (Slovenian locale, LLM listener fix) |
| Size | ~181k lines of Java, 164 services, 171 config classes, 170 meta classes |

Interpretation: the project is in maintenance mode with a two-to-three person bus factor. The last two years of work are almost entirely InMoov2 polish and LLM/VLM glue, not framework evolution. Any replacement will not be racing an active upstream.

## Key takeaways for the replacement

1. **The core idea is sound and worth keeping as a concept:** every capability is a named service with a self-describing method surface; a method's return value is a publishable event; composites are built from "peers" whose keys are owned by code and whose names/types are owned by config.
2. **Security is absent in practice, not just weak.** `WebGui.isAuthorized` is a stub returning false and is never called; every connection is `user=root`; the server binds `0.0.0.0:8888`; TLS is opt-in self-signed; LLM/VLM passwords are plain fields in YAML.
3. **Threading and messaging are hand-rolled and inconsistent.** One inbox thread and one outbox thread per service built on `LinkedList` plus wait/notify; the inbox silently drops at 1,024 messages; local `send()` runs synchronously on the caller's thread while remote sends are async; `sendAsync` double-enqueues; message ids are `currentTimeMillis()`.
4. **Config is "plan as YAML" with side effects.** Loading a config writes defaults to disk, emits nulls and Java class tags, and mixes transient wiring (UI listeners) with persisted intent. There is no separation of topology, calibration and behaviour.
5. **Python is second-class.** Scripting is Jython 2.7.2 (no numpy, cv2, torch) or a globals-based Py4j bridge to CPython. InMoov gestures are Jython functions invoked by name through the message bus.
6. **No plugin system.** Services resolve by `Class.forName` under `org.myrobotlab.service.*`; adding a service means adding six files to the monorepo and rebuilding. Only library jars are dynamic (Ivy at runtime).
7. **Observability is vestigial.** Logback to `myrobotlab.log`, a Log service that mirrors log events to the UI, no metrics, no tracing, no health endpoint. The only heartbeat is the Arduino board-info message.
8. **The web UI is vendored AngularJS 1.5.3 with no build step**, 103 panel scripts selected by naming convention. The REST path grammar `/api/service/{name}/{method}/{json}` and the websocket `describe`/`addListener` handshake are the two things a replacement UI must re-provide.
9. **Hardware abstraction is the strongest layer.** Control/controller interface pairs (`ServoControl`/`ServoController`, etc.), by-name attach, virtual implementations, and a mature servo model (input-to-output mapper with clip/invert, rest, speed in deg/s, autoDisable idle timeout, synced servos, time-estimated blocking moves).
10. **Kinematics and simulation are prototypes.** `InverseKinematics3D` is a pseudo-inverse Jacobian over DH links with "orientation not supported"; the JMonkeyEngine "simulator" mirrors servo angles onto a 67 MB opaque `.j3o` scene. No URDF, no physics-backed testing.

## Concepts to preserve (ideas, not code)

- Named, self-describing services; `describe` drives the UI and remote proxies.
- "Method return is an event", but with declared typed topics instead of the `publishX` to `onX` naming convention.
- Peer composition (code-owned keys, config-owned names/types, shareable instances).
- Control/controller split with mandatory virtual implementations.
- Config as a plan: per-device files, a start registry, filtered persistence of intent only.
- Servo semantics: mapper, limits, rest, speed, autoDisable, sync, feedback-driven blocking moves.
- Location-transparent addressing (`name@process`) with gateways and loop guards.
- The ear-to-brain-to-mouth contract (`TextPublisher`/`TextListener`, start/end-speaking mute) so AIML, LLM and VLM are interchangeable.
- Lifecycle events observable by other services.
- Service metadata (description, category, dependencies, required keys) as first-class data.
- A CLI and REST grammar that mirror the message model exactly.

## Ten hard-won lessons the replacement must design for

1. Teardown from inside a service thread deadlocks; shutdown must be asynchronous, ordered and timeout-bounded.
2. Message identity must be a UUID or correlation id, never a timestamp.
3. Every gateway needed hop-history loop guards; build loop prevention into the transport.
4. Overload resolution at the JSON boundary is fragile; use explicit schemas and no overloads.
5. Backpressure must be an explicit per-topic policy (drop-oldest, block, coalesce), not an accident.
6. One send semantics everywhere: async by default, explicit await.
7. Declared topics and types instead of naming conventions and string concatenation.
8. Separate intent config from runtime state; loading must be pure.
9. Hardware links are sessions with versioning, heartbeats, resync and feedback-driven completion.
10. AuthN/AuthZ, secret references and TLS from day one; retrofits produce dead code paths.

---

# Detailed report (agent-produced, hand spot-checked)


Repo: `/Users/hewjoe/git/myrobotlab` (branch `develop`, HEAD `c86c28975`). 164 services under `src/main/java/org/myrobotlab/service`, 171 config classes, 170 meta classes. Core framework is `org.myrobotlab.framework` (Service.java 2,982 lines) plus `service/Runtime.java` (5,449 lines). All paths below are relative to the repo root unless absolute.

## 1. Runtime & service model

**Everything is a `Service`.** `Service<T extends ServiceConfig>` is abstract and `implements Runnable, Serializable, ServiceInterface, Broadcaster, QueueReporter, FutureInvoker, ConfigurableService<T>` (`src/main/java/org/myrobotlab/framework/Service.java:92-93`). Each instance owns a `final transient Inbox inbox`, a `final Outbox outbox`, a `Thread thisThread`, a `Map<String,Timer> tasks`, a `MetaData serviceType`, and a `T config` (Service.java:103-186). The contract is `ServiceInterface` (`framework/interfaces/ServiceInterface.java`), which aggregates ~12 small interfaces (MessageSubscriber, MessageSender, StatePublisher, TaskManager, Attachable, Invoker …).

**Runtime is itself a Service** and a singleton: `public class Runtime extends Service<RuntimeConfig> implements MessageListener, ServiceLifeCyclePublisher, RemoteMessageHandler, ConnectionManager, Gateway, LocaleProvider` (`src/main/java/org/myrobotlab/service/Runtime.java:100`). The service registry is a **static** `TreeMap<String,ServiceInterface>` guarded by a static `processLock` (Runtime.java:139,149), annotated by the author with `FIXME - AVOID STATIC FIELDS !!!` (Runtime.java:129-137). `Runtime.getInstance()` (890-945) lazily creates the runtime, starts it, registers it, starts the in-process CLI, applies `RuntimeConfig`, then processes `-s name Type …` services, `-c config`, and `start.yml`.

**Construction.** `Service(String reservedKey, String inId)` (Service.java:619-690) sets `name`, `id` (= `ConfigUtils.getId()` for local), `typeKey` (canonical class name), primes `MethodCache.cacheMethodEntries(getClass())`, loads `MetaData.get(simpleName)`, loads localization `.properties`, creates Inbox/Outbox, reads an optional `resource/<Type>/version.txt`, and **self-registers** with `Runtime.register(new Registration(this))` if local. Every concrete service must therefore expose a `(String name, String id)` constructor; `Runtime.createService` instantiates by reflection via `Instantiator.getThrowableNewInstance(null, fullTypeName, name, id)` (Runtime.java:757) after rejecting names containing `@` or `/` (Runtime.java:674).

**Lifecycle** (documented in `doc/service-life-cycle.md` as a mermaid state diagram): `start(name,type)` → `load` → `loadService(plan,name,type,start,level)` → `getDefault`/`readServiceConfig` → `createServicesFromPlan` → `createService` → `setConfig` → `apply` → `startService` → `stopService` → `releaseService` → `release`. In code:

- `Runtime.start(name,type)` (Runtime.java:2706-2785): if the service exists, (re)start it; else build a `Plan`, `createServicesFromPlan`, start every created service except the requested one, then start `autoStart` sub-peers recursively, then `startService()` the requested one.
- `Runtime.loadService` (4718-4800) recursively walks `ServiceConfig.peers`, with precedence "user yml override > plan > generated default", and **writes the default yml to disk as a side effect** (`FileIO.toFile(configFile, yml)` at 4733 and 4742).
- `Runtime.createServicesFromPlan` (423-458) loops `RuntimeConfig.registry`, creates each, calls `addConfigListeners(sc)` then `apply(sc)`.
- `Service.startService()` (2079-2097): `outbox.start()`, `new Thread(this, name).start()`, `send("runtime","started",name)`. `stopService()` (2099-2111) flips `isRunning`, stops outbox, interrupts the thread, invokes `runtime.stopped`.
- `Runtime.releaseServiceInternal` (1953-2014): `purgeTasks()`, `stopService()`, recursively `release(peer.name)` for every peer, `unregister`.

Life-cycle events are published by Runtime as `created/registered/started/stopped/released` (Runtime.java:4356-4380, 3248-3270); `ServiceLifeCycleListener` services (Python, WebGui, Security) subscribe to them.

**Naming.** Short name + `@` + process id = full name (`Registration.getFullName`, `framework/Registration.java:108`). The process id comes from `RuntimeConfig.id`; when null it is generated by `NameGenerator.getName()` (adjective-noun word lists, `framework/NameGenerator.java`) in `Runtime.apply` (4874-4890). `CodecUtils.isLocal(name)` (`codec/CodecUtils.java:1465-1470`) treats a name without `@` as local.

**Peers.** `framework/Peer.java` = `{name, type, autoStart=true}`; the javadoc defines the convention `{parentName}.{peerKey}` (e.g. `i01.head`) and explains that peer *keys* are hardcoded in the composite while peer *names/types* are config-swappable and shareable (e.g. `i01.headTracking.cv` and `i01.eyeTracking.cv` both resolving to `i01.opencv`). `ServiceConfig.peers` is a `Map<String,Peer>` (`service/config/ServiceConfig.java:37`) populated by `addDefaultPeerConfig(plan,name,key,type[,autoStart])` (67-86). `Service.startPeer(key)` (Service.java:1986-2001) simply looks up the peer name and calls `Runtime.start(peer.name)`; `releasePeer` (2033-2061) releases autoStart sub-peers recursively. **`ServiceReservation`** (`framework/ServiceReservation.java`, 52 lines) is a mostly-commented-out legacy struct (`type`, transient `state`) still used as a parameter type in `Runtime.getPeerName` (470) and `ServiceData.getOverrides`; `Peer` has effectively replaced it.

**Plan** (`framework/Plan.java`): a `LinkedHashMap<String,ServiceConfig>` always seeded with a `runtime` → `RuntimeConfig` entry whose `registry` list is the set of services to start; `put("runtime", …)` is a no-op once set (Plan.java:48-55). `Runtime.masterPlan` is `@Deprecated /* use the filesystem only no memory plan */` (Runtime.java:141-142), matching the FIXME in `doc/service-life-cycle.md`.

## 2. Messaging

**Message** (`framework/Message.java`): `msgId` (defaults to `System.currentTimeMillis()`, 110), `name` (destination, may carry `@id`), `sender`, `sendingMethod`, `historyList` (hops, loop prevention), `properties` (gateway metadata), `status` (`BLOCKING|RETURN`), `encoding`, `method`, `Object[] data`. Author comment: `FIXME msgId should be a String encoded value of src and an atomic increment` (50). `Runtime.getUniqueID()` (1410-1413) increments a counter and then **returns `currentTimeMillis()` anyway**, documented as "unique within a process, but not across processes… FIXME - terrible use a uuid".

**Subscriptions** are `MRLListener{topicMethod, callbackName, callbackMethod}` (`framework/MRLListener.java`) held per service in `Outbox.notifyList: Map<String, List<MRLListener>>` (`framework/Outbox.java:31`), lists being `CopyOnWriteArrayList` (Service.java:759). `subscribe(topic, method[, callback])` does **not** touch local state; it sends an `addListener` message to the topic service (Service.java:2146-2170), so the same path works for remote services and supports `*` wildcards on service or method names. Topic naming is purely convention: `CodecUtils.getCallbackTopicName` maps `publishX`→`onX`, `getX`→`onX`, otherwise `onX` (CodecUtils.java:527-537, with the author's note "subscribe to onMethod --- gets ---> onOnMethod :P").

**Any method is a topic.** `Service.invoke(Message)` → `invokeOn(false, this, method, data)` (Service.java:1182-1227, 1288-1362) resolves the method via `MethodCache`, calls it reflectively, and then `out(methodName, retobj)` — i.e. the **return value of every invoked method is enqueued on the outbox** and fanned out to whoever subscribed to that method name. `broadcast(method,…)` is the synchronous variant (`invokeOn(true, …)`) that calls local listeners on the caller's thread (1245-1262); Servo uses it for `publishServoMoveTo` (Servo.java:55).

**Threads and queues.** One inbox-consumer thread per service (`Service.run()`, 1678-1726: `getMsg()` → `preRoutingHook` → relay if not addressed to me → `preProcessHook` → `invoke`) and one outbox thread per service (`Outbox.initialThreadCount = 1`, Outbox.java:22; `run()` 101-166 relays addressed messages and fans out broadcasts). Both queues are `LinkedList` + `synchronized/wait/notify` with `maxQueue = 1024`; `Inbox.add` **drops** on overrun ("BUFFER OVERRUN dumping msg", Inbox.java:61-63) while `Outbox.add` only logs a warning and still enqueues (Outbox.java:81-86). Timers are per-service `java.util.Timer`s (`FIXME upgrade to ScheduledExecutorService`, Service.java:95). `Runtime.startConfig` sets `processingConfig = true // multiple inbox threads not available` (Runtime.java:2628).

**Send semantics differ by locality.** `send(name, method, data)` (Service.java:1790-1812) executes **synchronously on the caller's thread** via `invokeOn(true, si, …)` when the target is local, and only enqueues a Message when the target is unknown/remote. `sendAsync` (1818-1829) calls `send(msg)` and then `outbox.add(msg)` again — a visible double-enqueue bug. `sendBlocking` (1832-1960): local → direct `invoke(msg)`; remote → `waitOn` subscribes to the callback topic, spawns a `blocking-msg` thread to send, and waits on a lock with a default 1 s timeout (`FIXME CONFIGURABLE`, 1958); the code itself notes "possible race condition - counting on the delay of starting a thread" (1914-1916). Blocking returns are matched by key `"<name>.<method>"` in `Inbox.blockingList` (Inbox.java:13, 34-49).

**Serialization.** JSON is **Jackson** (`private static final ObjectMapper mapper`, CodecUtils.java:192; `toJson` 791) — Gson is not in the pom. YAML is SnakeYAML with `!!org.myrobotlab.service.config.XConfig` type tags; nulls are not suppressed (the suppression code is left commented out, CodecUtils.java:1389-1417). Remote parameters are decoded against the target method via `MethodCache.getDecodedJsonParameters` (Runtime.java:2577).

**Remote instances / gateways.** `Runtime.connect(url)` (Runtime.java:2457-2500) opens a `WsClient` to `…/api/messages?id=<myId>`, records a `Connection` with `user=root` hardcoded (2489), then sends `addListener(describe)` and a `describe` message; the README's sequence diagram (README.md:180-205) documents this handshake. Inbound frames hit `Runtime.onRemoteMessage` (2530-2612): decode, drop if `msg.containsHop(myId)` (cycle guard), `addRoute`, and either invoke locally (publishing the return via `si.out`) or relay through `send`. Anything implementing `Gateway` (WebGui, Py4j, JMonkeyEngine, Runtime) can carry messages; `Runtime.getGatway(remoteId)` (4207) consults a `RouteTable`. Non-Java remote services are materialised locally as ByteBuddy proxies from the `Registration.interfaces` list (`framework/ProxyFactory.java:13-60`). `mrl://` URIs appear only in a javadoc on `Service.instanceId` (Service.java:116-118); the live transport is the WebGui websocket. Auto-reconnect is a stub (`checkConnections` 2429-2435; `FIXME implement autoReconnect` 2412).

## 3. Configuration system

`ServiceConfig` (`service/config/ServiceConfig.java`) has three framework fields: `type`, `peers`, and `listeners: List<Listener{method, listener, callback}>` (29-38); the constructor derives `type` from the class name (39-43). Config classes are resolved **by naming convention**: `org.myrobotlab.service.config.<Type>Config` (`getConfigType` 87-99), falling back to the generic type argument of `Service<T>` and finally to a bare `ServiceConfig` (113-150). Subclasses override `getDefault(plan, name)` to declare peers (e.g. `VLMConfig.getDefault` adds an `http` `HttpClient` peer, `service/config/VLMConfig.java`). `RuntimeConfig` adds `id, virtual, logLevel, locale, registry, resource` (`service/config/RuntimeConfig.java`).

Files live at `data/config/<configName>/<serviceName>.yml` (`Runtime.ROOT_CONFIG_DIR`, Runtime.java:189-190; `readServiceConfig` 4842-4866). `start.yml` at the working directory selects the config set at boot (Runtime.main 4556-4560; `ConfigUtils.loadStartYml`). `Runtime.startConfig(name)` (2625-2672) applies `runtime.yml`, then loads every registry entry's yml into a Plan and starts them. `Runtime.saveConfig(name)` (4966-5035) writes `getFilteredConfig()` of **every local service**; `Service.getFilteredConfig` (1507-1540) rebuilds `listeners` from the live outbox, strips `@webgui-client` subscriptions and the local `@id`, and sorts them. Individual services must additionally filter machine-generated routes — `Servo.getFilteredConfig` removes the six `onServoX` controller callbacks (Servo.java:111-119).

Peers are wired in YAML as `peers: {head: {name: i01.head, type: InMoov2Head, autoStart: true}}`; whether they actually start is decided by `runtime.yml`'s `registry` (Peer.java javadoc on `autoStart`). `Runtime.changeType` / `setPeerConfigValue` support re-typing peers (5385, Service.java:1452).

**VCS-friendliness assessment.** Positives: one file per service, deterministic alphabetical key order from SnakeYAML bean dumping, listeners sorted. Negatives, all visible in checked-in samples: explicit Java class tags (`!!org.myrobotlab.service.config.WebGuiConfig`), emitted nulls (`listeners: null`, `peers: null` in `resource/WebGui/webgui.yml` and `resource/Py4j/py4j.yml`), no comment preservation, defaults generated on load (noise diffs), `RuntimeConfig.id` regenerated per run when null, `PythonConfig.scriptRootDir` defaulting to the absolute `user.dir` (Python.java startService), and **secrets in plain YAML** (`LLMConfig.password`, `VLMConfig.password`) alongside a separate AES-encrypted `Security` store used by speech services (`Security.java:342-410`; `AbstractSpeechSynthesis.setKey/getKey` 299-301, 875-876). The InMoov2 repo ships no yml at all — everything is generated from `getDefault` code paths.

## 4. Scripting

**Python.java = Jython 2.7.2** (`pom.xml` `jython-standalone 2.7.2`; `PythonInterpreter` at Python.java:284, created in `createPythonInterpreter` 372-412 with `python.import.site=false`). Integration mechanics:

- On every service start, Python `exec`s a snippet `from org.myrobotlab.service import <Type>; <safeName> = Runtime.getService("<name>")` (`onStarted`, 668-683), so scripts see **live Java objects as globals** (`CodecUtils.getSafeReferenceName` sanitises dots).
- Message dispatch into scripts: `preProcessHook` (705-713) passes messages whose method is a real Java method on `Python`, otherwise queues them to an `InputQueue` thread that binds params as interpreter globals (`msg_<sender>_<method>_p0…`) and executes `method(p0,p1)` (71-120). `defaultInvokeMethod` (787-793) is the hook `Service.invokeOn` falls back to when a callback method doesn't exist on the target (Service.java:1322-1330; `MethodCache.getDefaultInvokeMethod` 264) — this is how a Python function becomes a subscription callback, and how InMoov gestures (Python functions named after gestures) are invoked by sending a message `python.<gestureName>()`.
- `PythonConfig`: `scriptRootDir`, `startScripts`, `stopScripts`, `modulePaths` (pure-Python 2.7 modules only). Single interpreter, single input thread; `exec` serialised.
- Limitations: Python 2.7 syntax/stdlib, no CPython extensions (numpy/opencv/torch), script errors surface only as `error()` statuses, globals-based dispatch.

**Py4j.java = CPython bridge** (`service/Py4j.java`, 722 lines). It creates a venv, `pip install py4j`, and spawns `resource/Py4j/Py4j.py` (`startPythonProcess` 470-528; probes `python3`/`python` 531-547); a `GatewayServer` (447) with callback server exposes the whole JVM, and Java holds an `Executor` proxy (`exec(code)`, `setName`) (451; `service/interfaces/Executor.java`). Java→Python messages go through `preProcessHook` → `handler.send(toJson(msg))` (359-375) and are dispatched in Python as `globals()[method](*data)` (Py4j.py `send`). Python→Java is direct: `self.gateway.jvm.org.myrobotlab.service.Runtime.getInstance()`; a `Service` wrapper class delegates attribute access to the Java object and subscribes by name (Py4j.py:22-40). Declared TODOs: single instance only, synchronous handler, `FIXME - REMOVE THIS - DO NOT SET ANY GLOBALS`. JSON parameters lose Java typing; `convert_array` hand-maps boxed types.

## 5. Web UI

`src/main/resources/resource/WebGui/app` is a **vendored AngularJS 1.5.3** app (index.html:31) with jQuery 2.1.4, Bootstrap 3.3.6, ui-router 0.2.18, ocLazyLoad, atmosphere.js 2.3.0, ace 1.2.2, d3/nvd3, chart.js 3.7.0 — no package.json/bower, no build step. `mrl.js` (1,631 lines) is the client runtime: it connects to `document.location.origin + '/api/messages?user=root&pwd=pwd&session_id=2309adf3dlkdk&id=webgui-client'` (mrl.js:114; comment at :6 says the JS client is effectively `runtime@webgui-client`), receives `describe` results to populate a service registry (290-345, state parsed from `registration.state`), and subscribes by sending `addListener` messages (168-176). Per-service panels are 103 `service/js/<Type>Gui.js` controllers + 109 `service/views/<Type>Gui.html` templates, selected by `simpleName + 'Gui.html'` (`service/serviceBodyDirective.js:86`).

Server side is **Atmosphere/Nettosphere on Netty** (`WebGui.getNettosphereConfig`, WebGui.java:306-345), binding `0.0.0.0:8888` (fields at 149, 177), 1 MB max frame. `WebGui.handle` (434-630) multiplexes: `/api` → list APIs; `/api/messages` → persistent websocket (first connect pushes `addListener(describe)` + `describe`); `/api/service/{name}/{method}/{jsonP…}` → REST path decoded by `CodecUtils.pathToMsg` (1051-1100) or POSTed JSON array body — exactly what `api-example.sh` shows (`curl -X POST http://localhost:8888/api/service/i01.chatBot/getResponse -d '["grog","hi there!"]'`). The same path grammar drives the in-process CLI (README "Path API Definition").

**Security: effectively none.** `WebGui.isAuthorized` returns `false` and is never called (807-816); `Security.isAuthorized` (575-632) implements user→group→per-service/method ACLs but its only caller is itself (636); every websocket connection is tagged `user=root` unconditionally (WebGui.java:740; Runtime.java:2489). TLS exists only as an opt-in **self-signed** Netty certificate (`setSsl`, 310-313, 1111), off by default. No OAuth, sessions, or CSRF. `Security` does provide an AES-encrypted key/secret store for cloud API keys (`service/Security.java:342-470`). Swagger: `codec/ApiSwagger.generateSwaggerYaml` exists but is referenced nowhere, and `Service.getSwagger()` returns `null` (Service.java:2545-2547).

## 6. Hardware/device abstraction

Control/controller pairs live in `service/interfaces/`: `ServoControl`/`ServoController`, `MotorControl`/`MotorController`, `PinArrayControl` (+Listener/Publisher), `I2CControl`/`I2CController` (+Bus variants), `SerialDevice`, `UltrasonicSensorControl`/`Controller`, `EncoderControl`/`EncoderController`, `NeoPixelControl`/`Controller`, `PortConnector`. Attach is bidirectional by name: `Service.attach(Attachable)` is overridden per type with `instanceof` dispatch (e.g. `LLM.attach`, LLM.java:706-719; `AbstractServo.attach` 239-258).

**Servo** = `AbstractServo` (1,210 lines, `service/abstracts/AbstractServo.java`) + thin `Servo` (237 lines). State: `MapperLinear mapper = (0,180,0,180)` with `inverted` and `clip` (AbstractServo:83; `apply` 1118-1170), `rest=90`, `speed` (deg/s, null = full), `idleTimeout=3000`, `autoDisable`, `syncedServos`, `TimeEncoder` default. `ServoConfig` fields: `autoDisable, enabled, idleTimeout, pin, rest, speed, inverted, clip, minIn/maxIn/minOut/maxOut, sweepMin/Max, controller, synced` (`service/config/ServoConfig.java`). `Servo.processMove` (Servo.java:9-106) clamps to input limits, enables on first move, cancels/re-arms the `disable` one-shot task, forwards to synced servos via `send(name,"moveTo")` (self-labelled "FIXME - poor implementation"), then `broadcast("publishServoMoveTo", new ServoMove(name, inputPos, mapper.calcOutput(inputPos)))` which the controller consumes (`ServoController.onServoMoveTo`). Blocking moves are *estimated* by `TimeEncoder.calculateTrajectory` and `sleep` ("cheesy", 92-104). Attaching a controller (AbstractServo:301-350) adds six `publishServoX → controller` listeners and sends `attach` back.

Controllers implementing `ServoController`: **Arduino**, **Adafruit16CServoDriver** (PCA9685, I2C), **Ssc32UsbServoController**. No Pololu service exists in this tree. `MotorController`: Arduino, RoboClaw, `AbstractMotorController` (Sabertooth via `PortConnector`; MotorHat4Pi/AdafruitMotorHat4Pi). `I2CController`: Arduino, Esp8266, I2cMux, RasPi (pi4j), Pcf8574. `PinArrayControl`: Ads1115, Mpr121, Pcf8574, VirtualArduino (and Arduino via `AbstractMicrocontroller`). Encoders: Amt203Encoder, As5048AEncoder.

**Arduino** (`service/Arduino.java`, 2,373 lines) speaks the generated `Msg` protocol (`arduino/Msg.java`: `MAGIC_NUMBER=170`, `MAX_MSG_SIZE=64`, `MRLCOMM_VERSION=68`). `connect` enables acks, starts a `BoardInfoPoller` heartbeat, waits ≤4.5 s for `boardInfo` and rejects version mismatches (Arduino.java:595-623). `isVirtual()` swaps the serial link for `VirtualArduino` backed by a Java port of MrlComm (`arduino/virtual/MrlComm.java`; Arduino.java:571). Known soft spots are self-documented: "Ack Timeout seen. TODO: consider resetting the com port … re syncing all devices" (2233), "it might get into a race condition" (1621), "CHEESEY HACK" for PWM (2218), 19 FIXMEs.

## 7. Kinematics / simulation

`org.myrobotlab.kinematics`: `DHLink`, `DHRobotArm`, `IKEngine`, `Matrix`, `Point`, `Pose`, `CollisionDectection`, `Map3D`, `DruppIKSolver`, `Gesture`. `InverseKinematics3D` (`service/InverseKinematics3D.java`) takes DH parameters and does "pseudo-inverse jacobian gradient descent"; its header states "Rotation and Orientation information is not currently supported", publishes `publishJointAngles` and consumes joystick/point input. Tests `IKInMoovArmTest`, `LloydIKTest`, `InverseKinematics3DTest` exist.

`JMonkeyEngine` (`service/JMonkeyEngine.java`, 2,863 lines) is a jME3 3.x scene host with Bullet physics deps (`jme3-bullet`, `jme3-blender` in pom) that `implements Gateway, Simulator, EncoderListener, IKJointAngleListener, ServoStatusListener, ServoControlListener` (124), loading `.j3o`/Blender models and mirroring servo moves onto nodes. The `Simulator` interface is empty (`service/interfaces/Simulator.java`, one commented method). The class carries ~30 FIXMEs; the header itself says the simulator "should be treated as a gateway, the service 'twins' … are 'remote'" but isn't yet. `WebXR` and `Blender` services exist alongside; the README demo gif shows WebXR + InMoov2 simulator.

## 8. Perception / AI composition

- **OpenCV** (`service/OpenCV.java`, 2,256 lines) extends `AbstractComputerVision implements ImagePublisher`, runs a `VideoProcessor` thread over a filter chain of 62 `opencv/OpenCVFilter*` classes (Canny, FaceDetect/DNN, Yolo, LKOpticalTrack, Tesseract, KinectDepth, …), on JavaCV 1.5.11 (`meta/OpenCVMeta.java`). `getBase64Image()` is the hand-off used by VLM.
- **OpenNi** wraps SimpleOpenNI (Kinect v1; custom jars from the MRL S3 repo, pom.xml:1109-1116) and admits "draw/graphics should be in OpenNIGUI" (OpenNi.java:414-416).
- **Speech out**: `AbstractSpeechSynthesis` (`TextListener`, `KeyConsumer`) subclasses IndianTts, LocalSpeech, MarySpeech, NovelAI, Polly, RemoteSpeech, VoiceRss, WebkitSpeechSynthesis. **Speech in**: `AbstractSpeechRecognizer` subclasses Sphinx and WebkitSpeechRecognition (browser-side, "requires the webgui to be running", WebkitSpeechRecognition.java:13). Recognizer features: wake word, `lockOutAllGrammar`, and muting on `onStartSpeaking/onEndSpeaking` from the mouth (AbstractSpeechRecognizer.java:196-280).
- **Chatbot**: `ProgramAB` (AIML via `program-ab-kw`) `implements TextListener, TextPublisher, UtterancePublisher/Listener, ResponsePublisher`; `getResponse` invokes `publishResponse` and `publishText` (ProgramAB.java:291-292).
- **LLMs**: `LLM` (OpenAI/Ollama chat completions over `HttpClient`; `LLMConfig`: url, model `llama3`, system prompt, `maxHistory`, `stream`, wake/sleep words), legacy `Gpt3`/`OpenAI`. **VLM** (commit `da66323d8`, `service/VLM.java` 571 lines + `VLMConfig`, `VLMMeta` with `ollama4j 1.0.79`, `VLMGui.js/html`, `VLMTest`): default model `llava`, `getResponseFromCamera(cvName, prompt)` does `invokeOn(cvName, "getBase64Image")` then POSTs to Ollama `/api/generate` (VLM.java:296-310); it also implements `ImageListener` so any `ImagePublisher` can push frames, and republishes results as `publishText/publishUtterance/publishResponse` (`publishSpeech=true`) so it can be wired straight to a mouth.

**The ear → brain → mouth pattern** is pure name-based pub/sub established by `attach`: `ear.attach(chatbot)` adds `publishText → chatbot.onText` (AbstractSpeechRecognizer:148-153); `chatbot.attach(mouth)` adds `publishText → mouth.onText` (ProgramAB:181; AbstractSpeechSynthesis.onText 392); `mouth.attach(ear)` routes `publishStartSpeaking/EndSpeaking` back so the ear stops listening while talking. LLM/VLM slot into the same `TextListener/TextPublisher/UtterancePublisher` sockets (LLM.attach 706-719), so swapping ProgramAB for an LLM is a config/type change.

## 9. Logging / monitoring

SLF4J over **Logback** configured programmatically (`logging/LoggingSLF4J.java` imports `ch.qos.logback.*`; no `logback.xml` in resources), default file `myrobotlab.log` (`logging/LoggingFactory.java:7`), plus log4j bridges in the pom. The **Log service** (`service/Log.java:49`) is a Logback `Appender<ILoggingEvent>` that windows entries and publishes `publishLogEvents` to the UI. Service-level status is `error/warn/info(...)` → `publishStatus` with a 1 s broadcast throttle (Service.java:2200-2290). Metrics are vestigial: `QueueStats`/`publishQueueStats` stubs (1607, 2311), `Runtime.getUptime/getFreeMemory/getBatteryLevel`. There is no health endpoint, no Prometheus/OpenTelemetry, no tracing; the only heartbeat is Arduino `BoardInfo` polling. `Runtime.noWorky` (3200) uploads logs to myrobotlab.org for support.

## 10. Build / deploy / packaging

Maven, `maven.compiler.source/target 11` (pom.xml:93-94), project version `0.0.1-SNAPSHOT` with Jenkins stamping `1.1.${BUILD_NUMBER}` (`Jenkinsfile`, `version.txt` = 1.1.0). 149 `<dependency>` entries across six repositories including a MyRobotLab S3 "artifactory" for custom jars (SimpleOpenNI, voices, OpenCV model zips). Plugins: shade (fat `myrobotlab.jar`), assembly (`assembly.xml` zips `myrobotlab.sh/.bat`, README.html, jar), git-commit-id, surefire (single reused fork), jacoco. **Runtime dependency fetching**: each `<Type>Meta` declares `addDependency(groupId, artifactId, version[, ext])` (e.g. `OpenCVMeta`), `ServiceData.generate()` scans all service classes for their meta (`framework/repo/ServiceData.java:95-130`, cached to `serviceData.json`), and `IvyWrapper` renders `ivy.xml` and retrieves into `libraries/jar` + `libraries/native` (`framework/repo/IvyWrapper.java:92,308`). `myrobotlab.sh` runs `--install` when `libraries/repo.json` is missing, then launches `Runtime -s log Log security Security webgui WebGui intro Intro python Python`. Java ≥11 is checked by the shell script, but `Runtime` hardcodes `vmVersion = "11"` (Runtime.java:2943), making the in-code check dead. OS: Windows/Linux/macOS via `Platform`, Raspberry Pi via pi4j. Footprint is large: jME3+LWJGL, JavaCV platform natives, MaryTTS voices, Solr/Lucene, Kafka, Docker-java, etc.

## 11. Extension model

Minimum for a new service `Foo` (the VLM commit is the canonical six-file example):
1. `org.myrobotlab.service.Foo extends Service<FooConfig>` with a `(String name, String id)` constructor; public methods are automatically the RPC/pub-sub surface; `publishX` methods define topics.
2. `org.myrobotlab.service.config.FooConfig extends ServiceConfig` — found by naming convention (`ServiceConfig.getConfigType`) or the generic type argument; override `getDefault` for peers.
3. `org.myrobotlab.service.meta.FooMeta extends MetaData` — description, categories, `addDependency`, `setAvailable`, `setRequiresKeys` (`ServiceData.getFullMetaTypeName` 158-166; `MetaData.get` 309-318). Services without one hit "does not have a static getMetaData method" during `ServiceData.generate`.
4. Optional UI: `resource/WebGui/app/service/js/FooGui.js` + `views/FooGui.html` (AngularJS controller/template looked up by simple name).
5. Optional `resource/Foo/Foo.py` example script and `resource/Foo/foo.yml`.

There is **no plugin mechanism**: types resolve via `Class.forName` under `org.myrobotlab.service.*` (`CodecUtils.makeFullTypeName`), `serviceData.json` is regenerated from the classpath, and the only dynamic path is Ivy-fetched *library* jars on the system classpath. Out-of-process services are possible only as proxies (`ProxyFactory`/`Registration.interfaces`), which is how Py4j and the JS client appear in the registry.

## 12. Test strategy

158 test files (`src/test/java/org/myrobotlab/**`): 50 under `service/` (ServoTest, ArduinoTest/ChaosTest, VirtualArduinoTest, WebGuiSocketTest, PythonTest, VLMTest…), framework tests (AttachTest, BlockingTest, ConfigTest, MethodCacheTest, ProxyFactoryTest, ServiceLifeCycleTest, TaskTest), plus codec/kinematics/opencv/serial packages. `test/AbstractTest` sets `Runtime.getInstance().setVirtual(true)` and `releaseAll` in teardown (AbstractTest.java:114,170); `ChaosMonkey` exists. Virtual hardware: `VirtualArduino` (Java MrlComm), `virtual/VirtualServo`, `VirtualMotor`. Surefire runs everything in one reused JVM and excludes `integration/*`; jacoco is wired but no threshold. Impression: core messaging/config/lifecycle have real coverage; hardware paths are covered only through the virtual Arduino; several `*Test` classes (PollyTest, DiscordBotTest, SolrTest, MarySpeechTest) need network/keys; the static singleton Runtime makes tests order-sensitive.

---

## (a) Strengths / weaknesses for a Python developer wanting a modern, secure, observable platform

**Strengths**
- Uniform model: every capability is a named service with a reflective RPC + pub/sub surface; "any method is a topic" makes wiring trivial and introspectable (`describe`).
- Control/controller interface pairs (`ServoControl`/`ServoController` etc.) decouple logical devices from buses; virtual implementations exist.
- Composite services via peers with config-swappable types and shareable instances (`i01.opencv`) is a genuinely good robot-assembly idea.
- Location transparency: the same `name@id` + gateway scheme serves browsers, remote JVMs, CPython, and (conceptually) simulators.
- Config-as-plan: declarative YAML per service + a registry of what to start; `getFilteredConfig` separates persisted vs transient wiring.
- Rich, battle-tested hardware/servo semantics (mapper, limits, rest, speed, autoDisable, sync, encoder feedback).
- Deep ecosystem (OpenCV filters, TTS/ASR, AIML, LLM/VLM) already composed through one abstraction (TextPublisher/TextListener/Utterance).

**Weaknesses**
- Security is absent in practice (dead `isAuthorized`, hardcoded root, 0.0.0.0 bind, self-signed-only TLS, secrets in YAML).
- Threading is hand-rolled (`LinkedList` + wait/notify, one thread per service, `Timer`s), with inconsistent semantics (`send` local = synchronous caller-thread call; remote = async), documented races and deadlocks on shutdown, and silent drops at 1024.
- Message identity is `currentTimeMillis()`; no correlation ids, no tracing, no metrics, no health.
- Everything is static/singleton (`Runtime.registry`, `processLock`, MethodCache), hostile to tests and multi-tenancy.
- String-convention topic naming (`publishX`/`onX`) and reflective overload resolution with boxed/ordinal fallbacks (`MethodCache.getMethod` 345-400) are fragile at the JSON boundary.
- Scripting is Jython 2.7 (no numpy/torch) or a globals-based Py4j bridge; no first-class Python service type.
- Config loading has side effects (writes files), emits nulls and Java type tags, mixes transient and persistent state.
- No plugin system; 149 Maven deps + Ivy-at-runtime; large footprint; AngularJS 1.5 UI with no build.
- 769 `FIXME`s in `src/main` (59 in Runtime alone) — the authors themselves flag most of the above.

## (b) Concepts worth preserving (ideas, not code)

1. Named services with a self-describing method surface, discoverable at runtime (`describe` → registrations → UI panels).
2. "Return value of a method is a publishable event" — collapse RPC and pub/sub into one model, but with explicit, typed topic declarations instead of name conventions.
3. Composite services with peer *keys* (stable, code-owned) vs peer *names/types* (config-owned, shareable).
4. Control/controller split with controller-agnostic logical devices and by-name attach, plus mandatory virtual implementations.
5. Config-as-plan: per-service config files + a registry of what to start, with filtered persistence (persist intent, not transient wiring), defaults generated from code.
6. Servo semantics: input→output mapping with clip/invert, min/max, rest, speed, autoDisable/idle timeout, sync, encoder-driven blocking moves.
7. Location-transparent `name@process` addressing with gateways, hop/loop guards, and remote proxies for foreign-language services.
8. The ear → brain → mouth composition contract (`TextPublisher/TextListener/Utterance`, start/end-speaking mute) that lets AIML, LLM and VLM be swapped.
9. Per-service lifecycle events (`created/started/stopped/released`) that other services (scripting, UI, security) can observe.
10. Service metadata (description, category, dependencies, "requires keys", license) as first-class, machine-readable data.
11. A one-process CLI and REST path grammar (`/{service}/{method}/{json}`) that mirror the message model exactly.

## (c) Top 10 gotchas a replacement must handle (learned the hard way)

1. **Shutdown/release from inside a service thread deadlocks** — `releaseAll` must run on a separate thread ("almost always causes a deadlock", Runtime.java:2135-2140) and `shutdown` sleeps 1 s before `System.exit` because exiting while specialised threads run "will actually end up in a deadlock" (2262-2264). Design: ordered, async, timeout-bounded teardown that never joins the caller.
2. **Message identity and correlation** — ids from `currentTimeMillis()` collide and aren't cross-process unique (Runtime.java:1402-1413; Message.java:50); blocking replies are keyed by `name.method` strings (Inbox.java:34). Use UUIDs/correlation ids and per-request futures.
3. **Cyclic routing across gateways** — every bridge needed hop-history checks (`Message.historyList`; Runtime.java:2545-2548; WebGui.java:547-551). Build loop prevention and routing into the transport, not each gateway.
4. **Overload resolution at the JSON boundary** — parameters arrive untyped; `MethodCache` boxes primitives and falls back to arity-only ("ordinal") matching with `isAssignableFrom` (MethodCache.java:345-400), and null params break lookup. Prefer explicit schemas (Pydantic) and no overloads.
5. **Backpressure is undefined** — inbox drops silently at 1024, outbox grows unbounded with a warning (Inbox.java:61-63; Outbox.java:81-86); high-rate publishers (OpenCV frames, encoder data) interact badly with slow subscribers. Make queue policy explicit per topic.
6. **Local vs remote send semantics diverge** — `send()` to a local service runs on the caller's thread (Service.java:1790-1800), `sendAsync` double-enqueues (1818-1829), `sendBlocking` relies on thread-start timing (1914-1916). One semantics, async by default, with explicit awaits.
7. **Naming-convention coupling** — `publishX`→`onX` (with `onOnX` artefacts), config class and meta class discovered by name suffix, peer names by `parent.key` string concatenation, Python globals from sanitised service names. Replace with declared topics/types and a real registry.
8. **Config persistence captures transient wiring** — saved listeners must be filtered of UI clients and controller callbacks (Service.java:1507-1540; Servo.java:111-119), loading writes defaults to disk (Runtime.java:4733,4742), nulls and type tags leak, ids churn. Separate "intent" config from runtime state; make loads pure.
9. **Hardware links need sync, versioning and heartbeats** — MrlComm handshake (`MRLCOMM_VERSION`), acks with timeouts, 4.5 s board-info wait, device re-sync after reconnect, servo first-move enable and idle auto-disable timers, time-estimated blocking moves (Arduino.java:595-623, 2233; Servo.java:20-104). Treat device sessions as state machines with explicit resync and feedback-driven completion.
10. **Security must be designed in, not retrofitted** — the retrofit produced dead `isAuthorized` paths, hardcoded `user=root&pwd=pwd`, wildcard binding and plaintext YAML passwords (WebGui.java:740,807-816; mrl.js:114; LLMConfig). Add authn/z, per-service ACLs, secret references and TLS from day one.

Bonus: the static singleton (`Runtime.registry`, `FIXME - AVOID STATIC FIELDS`, Runtime.java:129-137; "if you make this static it borks things", Service.java:188-190) and the hardcoded `vmVersion = "11"` (Runtime.java:2943) show how process-global state and environment checks rot; model the runtime as an injectable object with one process per robot instance.
