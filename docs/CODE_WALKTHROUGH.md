# Beginner code walkthrough

This guide explains how the active UnderBot code fits together. It is written
for teammates who are new to Python, ROS 2, or robot software. Read this before
changing runtime code. The exact ROS topic names and message formats live in
`ROS_INTERFACES.md`; this guide explains the control flow around them.

## The five parts of the project

| Part | Main folder | What it does |
| --- | --- | --- |
| Robot model | `models/r09/underbot_description/` | Describes links, joints, geometry, limits, collision shapes, and estimated inertias |
| Station | `robot_station/` | Starts ROS processes, validates requests, publishes status, routes AI questions, and runs navigation demonstrations |
| Perception | `perception/` | Captures camera/audio data, runs YOLO, tracks detections, and connects recognition memory |
| Simulation | `simulation/` | Loads the same R09 model in PyBullet or native Windows Gazebo |
| User interface | `robot-station-extension/` | Implements the custom Foxglove controls, telemetry, chat, and voice panel |

The physical motor, arm, gripper, and sensor adapters do not exist yet. A topic
named `cmd_vel` is still only a command request until a validated hardware
adapter forwards it and measured feedback confirms motion.

## Recommended reading order

1. `README.md` for the project boundary and links.
2. `docs/ARCHITECTURE.md` for the computer/process layout.
3. `docs/ROS_INTERFACES.md` for topic names, message types, frames, and units.
4. `robot_station/start.py` to see which station processes are launched.
5. `robot_station/gateway.py` to see how ROS requests are validated and routed.
6. `perception/start.py`, `camera_node.py`, then `yolo_node.py` for the camera path.
7. `robot_station/navigation_core.py` and `fleet_core.py` for planning logic.
8. `simulation/README.md` before reading either simulator.

Tests named `test_*.py` are useful examples. A test normally constructs one
small input, calls the function, and checks the expected output.

## How a Python file runs

Many entry-point files end with:

```python
if __name__ == "__main__":
    main()
```

Python sets `__name__` to `"__main__"` when the file is run directly. Importing
the same file from a test does not call `main()`, so tests can safely use its
functions and classes.

Classes hold state. For example, `StationGateway(Node)` stores publishers,
subscriptions, timers, the last camera frame, and the current command. Methods
whose names start with `on_` are usually callbacks: ROS calls them when a message
arrives. Timer callbacks run periodically.

## Station startup

`robot_station/start.py` is a supervisor. It builds child-process commands and
starts:

```text
foxglove_bridge  -> WebSocket connection used by Foxglove
gateway.py       -> validation, status, AI routing, command timeout
demo publisher   -> optional synthetic station/navigation/fleet data
```

If any required child exits, the supervisor stops the group. Ctrl+C terminates
children in reverse order. Demo mode uses a localhost-only ROS domain so test
publishers do not accidentally join a robot network.

## Manual-control data flow

```text
Foxglove button held
  -> /station/cmd_vel (requested Twist)
  -> StationGateway.on_command()
  -> bounded_twist() limits speed and rejects NaN/infinity
  -> StationGateway.forward() applies the 350 ms freshness deadline
  -> /station/guarded_cmd_vel only when hardware_enabled=true
```

The gateway does not create the output publisher unless hardware forwarding is
explicitly enabled. Future low-level hardware must also enforce its own timeout
and emergency stop; the UI and Pi cannot be the only safety layer.

## Camera and detection data flow

```text
perception/start.py
  |-- camera_node.py -> /camera/emeet/image/compressed
  `-- yolo_node.py   -> annotated image, objects, poses, tracks, status

camera request OFF -> camera_node releases the device -> YOLO waits
```

`camera_node.py` owns the physical camera. `yolo_node.py` subscribes to recent
compressed frames and performs inference. When tracking is enabled, ByteTrack
assigns session-local IDs and `TrackHistory` adds bounded history. A track ID is
not a recognized identity and is not valid after the tracking process restarts.

The JSON result coordinates are image pixels measured from the top-left. They
are not metres or 3D positions. Camera timestamps are copied to derived results
so consumers can correlate the same observation.

## AI and voice data flow

Typed chat uses:

```text
Foxglove -> /station/ai/request -> StationGateway.on_chat()
  -> deterministic navigation/memory checks first
  -> Qwen route selection when needed
  -> LM Studio Qwen text or explicit single-image request
  -> worker thread places result in a queue
  -> ROS timer publishes /station/ai/response
```

The worker thread prevents a slow model call from blocking ROS callbacks. The
thread does not publish ROS messages directly; `drain_chat()` moves its result
back onto the ROS executor thread. Every request carries an ID so replies and
execution events can be correlated.

Push-to-talk audio uses a separate loopback voice proxy described in
`robot_station/AI_CHAT.md`. It sends one bounded recording to desktop Whisper,
publishes the transcript through the same ROS chat path, and sends the grounded
reply to desktop Kokoro for WAV playback. These models and services do not
become ROS nodes merely because the station calls them.

## Navigation and fleet planning

`navigation_core.py` contains a bounded static-grid demonstration:

- `astar()` searches free grid cells using eight-neighbour movement.
- `segment_is_free()` checks every grid cell crossed by a line segment.
- `plan_route()` uses a direct line when clear or simplifies an A* detour.
- `navigation_intent()` accepts a small explicit command grammar.

`fleet_core.py` adds time to the search state. Robot 1 reserves its planned
positions; Robot 2 searches for a route that stays separated at each step. The
planner tries both priority orders. This is cooperative simulation logic, not
Nav2, SLAM, localization, or a physical collision guarantee.

Map positions are metres in the `map` frame. Image pixels, latitude/longitude,
joint radians, and map metres must never be mixed.

## The two simulators

PyBullet is a fast fixed-base model/import check. Gazebo provides a native
Windows physics world, arm controls, and demonstration recording. They load the
same R09 description but have different purposes and are not connected to the
ROS station. See `simulation/README.md` for the comparison.

Gazebo joint demonstrations contain measured simulated joints and commanded
targets. They do not contain physical-robot feedback. Assisted pick-and-place
uses a deliberately nonphysical detachable constraint and labels its data as
training-only.

## Common patterns used in this repository

- `time.monotonic()` measures deadlines. It cannot jump when the computer clock
  changes.
- `Path(__file__)` builds paths relative to source code instead of the terminal's
  current folder.
- `try/finally` releases cameras, ROS nodes, files, and child processes even when
  an error occurs.
- Bounded `deque` and `queue.Queue` objects prevent unbounded memory growth.
- `json.loads()` parses wire data; code validates types and limits before use.
- A leading underscore, such as `_single_intent`, marks an internal helper.
- Constants use uppercase names; classes use `CapWords`; functions use
  `lowercase_with_underscores`.

## Making a safe first change

1. Create a short-lived branch from `main`.
2. Read the component README and its existing tests.
3. Change one behavior or explanation at a time.
4. Preserve documented topic names, frames, units, JSON fields, and safety
   limits unless the whole interface is deliberately revised.
5. Add or update a meaningful test when behavior changes.
6. Run the component checks from `CONTRIBUTING.md`.
7. Open a pull request and explain the trigger, new behavior, and validation.

Good beginner tasks include improving an error message, documenting a verified
fact, adding a parser example, or adding a test for an existing boundary. Do not
start with hardware forwarding, command arbitration, authentication, or safety
timeouts.

## Debugging questions

When something does not work, ask these in order:

1. Which process should produce the data?
2. Is that process running, and did it report an error?
3. Which topic or file carries the data?
4. Is the value synthetic, measured, replayed, or a command request?
5. Are the frame, units, timestamp, and message type correct?
6. Is the consumer connected to the same ROS domain and network scope?
7. Is a freshness timeout intentionally rejecting stale data?

Avoid fixing a display problem by inventing data in another component. Repair
the producer, connection, or contract that owns the missing information.
