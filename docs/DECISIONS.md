# Engineering decisions

This file records durable project choices. Add an entry when changing a system
boundary, source of truth, public interface, runtime platform, data policy, or
safety property. Use a short status of Accepted, Superseded, or Proposed.

## D001: R09 is the robot-description source of truth

- **Status:** Accepted
- **Decision:** Maintain geometry, joints, limits, collisions, inertial data,
  and simulator configuration in `models/r09/underbot_description`.
- **Reason:** One active model prevents simulation, visualization, and future
  hardware adapters from silently using different dimensions or limits.

## D002: Separate the Pi runtime from the Windows workstation

- **Status:** Accepted
- **Decision:** The Raspberry Pi is the eventual high-level robot computer for
  perception, planning, task sequencing, ROS publication, and hardware adapters.
  Windows hosts development, Foxglove, training, PyBullet, and native Gazebo.
- **Reason:** The Pi matches the eventual onboard environment while Windows has
  the storage, display, and compute needed for development and simulation.

## D003: Keep time-critical safety below the Pi

- **Status:** Accepted
- **Decision:** An MCU or retained vendor controller must enforce local limits,
  deadlines, watchdog stops, and fault behavior. Reconnection starts stopped and
  never resumes an old command automatically.
- **Reason:** The robot must reach a safe state if ROS, networking, the Pi, the
  UI, or an AI process stalls or fails.

## D004: Keep native Gazebo isolated until an explicit ROS adapter exists

- **Status:** Accepted
- **Decision:** Current Gazebo control uses Gazebo Transport on Windows and does
  not forward station ROS commands to hardware. A future adapter must implement
  the documented shared command/state contract.
- **Reason:** Explicit isolation prevents simulation controls and synthetic state
  from being mistaken for physical commands or measurements.

## D005: Store observations separately from actions

- **Status:** Accepted
- **Decision:** Imitation-learning demonstrations store timestamped observations,
  commanded actions, measured state, and task results as separate fields.
- **Reason:** Training and evaluation need to distinguish what the policy saw,
  what was requested, what the simulator or robot actually did, and whether the
  task succeeded.

## D006: Keep private and generated runtime data out of Git

- **Status:** Accepted
- **Decision:** Credentials, databases, recognition samples, recordings,
  downloaded models, virtual environments, caches, and generated demonstrations
  remain ignored or stored outside the repository.
- **Reason:** These files are private, large, machine-specific, or reproducible
  and do not belong in the maintained source tree.

## D007: Ground project conversation with a compact knowledge graph

- **Status:** Accepted
- **Decision:** Maintain verified project entities and relationships in
  `ontology/underbot.ttl` and supply a bounded snapshot to the text-only station
  gateway, which passes it to the Qwen conversational model served by LM Studio
  on the team inference workstation. Keep people memory and live robot
  observations in their existing stores.
- **Reason:** The assistant needs stable project context to explain components
  and recommend resources without confusing documentation with live telemetry or
  inventing relationships. A compact snapshot adds no Pi parser dependency.

## D008: Let Qwen route typed questions while voice remains push-to-talk

- **Status:** Accepted
- **Decision:** One typed Send action asks Qwen to select text or vision. Only a
  vision route sends one fresh camera JPEG to the configured multimodal Qwen
  model. A distinct push-to-talk action sends one bounded microphone recording
  through a loopback-only voice adapter to desktop Whisper. Its transcript uses
  the normal ROS chat path before the bounded reply is sent to desktop Kokoro.
  Neither sensor is continuously supplied to an AI.
- **Reason:** Natural model routing avoids UI model selection while bounded sensor
  capture keeps compute use, evidence, and failure states understandable.

## D009: Use a modular monorepo while interfaces are evolving

- **Status:** Accepted
- **Decision:** Keep the active robot description, Pi/ROS software, perception,
  station, navigation, and simulation in this repository with path-based
  ownership. Contributors use GitHub issues, short-lived branches, reviewed pull
  requests, and a protected `main` branch. Split a component only after it has a
  distinct maintained runtime, versioned interfaces, independent validation,
  and an independent release need.
- **Reason:** The current components share the R09 model and rapidly evolving
  ROS and hardware contracts. Keeping them together makes cross-component
  changes reviewable and testable without copying models or coordinating
  several repository releases.

## D010: Move heavy conversational inference to LM Studio

- **Status:** Accepted
- **Decision:** Serve Qwen through LM Studio's OpenAI-compatible API on
  `AMBRO_PC` and let the Foxglove station call that endpoint over Tailscale.
  Preserve the existing ROS request/response contract and Python validation.
  Keep the Pi LUCA dashboard as a separate robot-screen interface.
- **Reason:** The desktop can run a larger model while the Pi retains ROS,
  perception, memory, and future hardware responsibilities. Preserving the ROS
  boundary avoids coupling Foxglove panels to a model vendor's protocol.

## D011: Stream STM32 IMU telemetry in a versioned binary serial frame

- **Status:** Accepted
- **Decision:** The Nucleo-F446RE reads two MPU-6050s (robot body, id 0;
  Kinect camera, id 1) at 200 Hz each, computes attitude with one onboard 6-axis
  Mahony filter per IMU, and sends each sample as a 58-byte little-endian frame
  (sync, version, message type, length, per-IMU sequence, payload starting with
  the IMU id, CRC-16/CCITT-FALSE) over UART at 460800 baud. A single Pi STM32
  bridge ROS node decodes all STM32 message types from that stream. Timestamps
  are STM32 microseconds; the bridge maps them to ROS time.
- **Reason:** Filtering on the MCU uses the sensor's own timing, and a framed,
  sequenced, CRC-checked binary format keeps bandwidth low while making drops
  and corruption detectable. The message-type field lets later telemetry share
  the link and parser.
