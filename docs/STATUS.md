# Project status

Last reviewed: 2026-12-09.

This is the concise implementation ledger. `VALIDATION.md` records validation
evidence; `ROS_INTERFACES.md` records the live interface contract.

## Implemented

- R09 is the active robot description, with URDF/Xacro, meshes, joint limits,
  collision geometry, inertial estimates, and simulator configuration.
- PyBullet imports the portable R09 model and checks joints, limits, dynamics,
  and gripper coupling.
- Native Windows Gazebo loads R09, runs physics, accepts coordinated arm targets,
  performs bounded position inverse kinematics, and records/replays
  pick-and-place demonstrations.
- The ROS 2/Foxglove station publishes bounded command/status interfaces, world
  state, AI request/response messages, and synthetic telemetry for UI testing.
- A compact Turtle project knowledge graph is supplied to the conversational AI
  so it can explain verified components, relationships, repositories, documents,
  and their implementation status.
- Static-map navigation and two-robot fleet demonstrations implement planning,
  collision guards, cancellation, deadlines, correlated events, and selected
  per-robot manual velocity control in the Foxglove panel.
- Camera publication, YOLO object/pose inference, annotated images, optional
  audio, local recognition-memory integration, and optional session-local
  ByteTrack multi-object tracking are implemented. Foxglove can release and
  resume the workstation camera; inference idles while capture is off.
- The combined Windows fleet launcher starts the live camera, inference,
  recognition database, two-robot fleet demo, and Foxglove bridge on port 8767;
  it refreshes relocation-sensitive private database paths at startup.
- Authenticated team dashboard access is configured over Tailscale. Foxglove
  Bridge binds to the workstation's tailnet address, and a restricted firewall
  rule admits port 8767 only from Tailscale addresses. The navigation dashboard
  is shared as a Foxglove organization layout.
- The Raspberry Pi local PostgreSQL memory store and synchronization service
  were deployed and checked with stored images. Offline queue recovery was
  exercised.
- Foxglove typed chat uses the existing ROS request/response contract while
  Qwen inference, strict text/vision routing, camera prompts, and navigation
  interpretation use LM Studio's OpenAI-compatible API on `AMBRO_PC`.

## Partly implemented or not fully validated

- STM32 IMU firmware (`firmware/stm32/`) reads two MPU-6050s (robot body and
  Kinect camera) at 200 Hz each on a Nucleo-F446RE, removes startup gyro bias,
  runs a 6-axis Mahony filter per IMU, and
  sends accel (m/s^2), gyro (rad/s), quaternion, and microsecond timestamp in a
  versioned, CRC-checked UART frame tagged with the IMU id. Host tests cover the filter, encoder, and
  reference decoder. It has not been built in STM32CubeIDE, flashed, or measured
  on hardware, and the Pi STM32 bridge ROS node that will publish it does not
  exist yet.

- ByteTrack is integrated for the stationary workstation camera, but live ID
  stability, crossing-person behavior, moving-camera behavior, and Pi performance
  still require measured validation.
- Pi camera and continuous recognition nodes have launch scripts, but live Pi
  camera throughput and Foxglove display have not been validated.
- The LM Studio migration is covered by bounded request and parser tests. A live
  `qwen/qwen3.5-9b` text completion, strict-schema completion, and correlated
  ROS `/station/ai/request` to `/station/ai/response` exchange were validated
  through `AMBRO_PC` over Tailscale on 2026-11-30. Continued availability still
  depends on that workstation, port `1234`, and the loaded model.
- The configured Qwen model now receives explicit single-image requests through
  LM Studio. Live camera-description accuracy, compatibility, and latency still
  require measured validation.
- The Foxglove microphone adapter now sends bounded multipart WebM recordings to
  desktop Whisper `/inference`, routes transcripts through the ROS/LM Studio chat
  path, and sends bounded reply text to Kokoro `/tts` for WAV playback. Adapter
  and browser protocol tests pass, but ports `8081` and `8082` were offline on
  2026-12-01, so live speech input and playback still require end-to-end validation.
- The station keeps six recent dialogue turns in volatile memory for conversational
  references. Validated robot commands still use only the current request.
- Assisted Gazebo pick-and-place can complete using a detachable grasp
  constraint. The grasp is deliberately nonphysical and is not a contact-only
  manipulation result.
- Gazebo demonstrations are training-data infrastructure. No imitation-learning
  policy has been trained or deployed.
- The current `robot_station/deploy-pi.ps1` file list is stale: it omits modules
  imported by `gateway.py`. The station should not be considered reproducibly
  deployed until the manifest and Pi dependencies are corrected.
- Direct vulnerable pins in the Pi memory environment have patched candidate
  versions. Windows imports and Pillow's Python 3.12 ARM64 wheel were checked,
  but the revised environment still needs an isolated Pi install, `pip check`,
  and memory verification because SSH authentication was unavailable.

## Not implemented

- Physical T12 base control or measured odometry.
- Physical arm and gripper control or joint feedback.
- MCU firmware/protocol, controller acknowledgements, hardware watchdog, fault
  path, and verified stop behavior.
- Production sensor calibration, localization, SLAM, and Nav2 integration.
- Gazebo-to-ROS integration for the current native Windows simulation.
- Shared arbitration for manual, navigation, imitation-learning, and stop
  commands.
- A trained imitation-learning or reinforcement-learning policy.
- A verified sim-to-real transfer process.

## Current priorities

1. Repair the Pi deployment manifest and define boot services for the station,
   perception, robot description, and future hardware adapters.
2. Define one versioned command/state contract shared by simulation and physical
   adapters, including sequence IDs, deadlines, acknowledgements, faults, and
   cancellation.
3. Identify and measure the physical base, arm, gripper, sensors, controllers,
   electrical limits, joint zeros, directions, and safe ranges.
4. Add a ROS adapter for Gazebo so the same task-level interface can be tested
   before hardware forwarding is enabled.
5. Improve contact and grasp behavior, then collect synchronized demonstrations
   only after observation/action schemas and success criteria are fixed.
