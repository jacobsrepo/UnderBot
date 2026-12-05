# ROS 2 interfaces

This document inventories the interfaces implemented in the repository. The
topics are real ROS 2 topics, but their source may be synthetic, manual, or live.
Consumers must use the source and mode fields rather than assuming a topic came
from physical hardware.

The station uses ROS 2 Jazzy. Demo mode uses domain 74, except the fleet demo,
which uses domain 75. The demo processes restrict discovery to localhost. The
Foxglove bridge accepts client publication only on the request topics allowed by
`robot_station/bridge.yaml`.

## Station gateway

Implemented by `robot_station/gateway.py`.

| Topic | Type | Direction | Contract |
| --- | --- | --- | --- |
| `/station/status` | `std_msgs/msg/String` | publish | JSON heartbeat including mode and hardware-enabled state |
| `/station/cmd_vel` | `geometry_msgs/msg/Twist` | subscribe | Operator motion request; not a direct motor command |
| `/station/camera_cmd` | `geometry_msgs/msg/Twist` | subscribe | Camera pan/tilt request; hardware forwarding is not implemented |
| `/station/camera/request` | `std_msgs/msg/String` | camera-node subscribe | JSON `{"enabled":true/false}`; OFF releases the workstation camera and idles inference |
| `/station/guarded_cmd_vel` | `geometry_msgs/msg/Twist` | publish | Bounded output created only when `hardware_enabled=true`; no physical consumer exists yet |
| `/station/ai/request` | `std_msgs/msg/String` | subscribe | JSON request with `id` and `text`; Qwen routes to text or vision. Optional boolean `vision` is a testing override |
| `/station/ai/response` | `std_msgs/msg/String` | publish | JSON response correlated by `id`, including the selected `model` |
| `/station/ai/plan` | `std_msgs/msg/String` | publish | JSON representation of an interpreted task/navigation plan |
| `/station/ai/world_state` | `std_msgs/msg/String` | publish | JSON snapshot assembled from current station observations |
| `/station/nav/request` | `std_msgs/msg/String` | publish | Demo navigation request; publisher is created only in demo mode |
| `/station/nav/status` | `std_msgs/msg/String` | subscribe | Navigation state, pose, goal, landmarks, and planner metadata as JSON |
| `/station/nav/events` | `std_msgs/msg/String` | subscribe | JSON lifecycle events such as accepted, completed, rejected, cancelled, or timed out |
| `/station/comms/request` | `std_msgs/msg/String` | subscribe | JSON `{"enabled":true}` or `false` |
| `/station/comms/status` | `std_msgs/msg/String` | subscribe | JSON state reported by the optional Pi communications adapter |

The gateway bounds planar commands to 0.2 m/s and yaw commands to 0.5 rad/s,
rejects nonfinite values, and publishes zero after the configured command
timeout, currently 0.35 seconds. This software guard does not replace a
controller-owned watchdog or emergency stop.

Gateway parameters are `hardware_enabled`, `mode`, `command_timeout`, `ai_url`,
`ai_model`, `vision_model`, `memory_python`, and `memory_config`. `ai_url` is an
LM Studio server or `/v1` URL; the gateway normalizes it to
`/v1/chat/completions`. Hardware is disabled by default.

## Perception

The EMEET names are historical identifiers for the current workstation camera
pipeline. A Pi camera may publish the same contract when it becomes the selected
live source.

| Topic | Type | Producer | Contract |
| --- | --- | --- | --- |
| `/camera/emeet/image/compressed` | `sensor_msgs/msg/CompressedImage` | `camera_node.py` | Source JPEG frames; frame `emeet_optical_frame` |
| `/camera/emeet/status` | `std_msgs/msg/String` | `camera_node.py` | JSON enabled/state, camera health, frame count, and active-capture average rate |
| `/perception/emeet/annotated/compressed` | `sensor_msgs/msg/CompressedImage` | `yolo_node.py` | Matching frame with detection and pose overlays |
| `/perception/emeet/objects` | `std_msgs/msg/String` | `yolo_node.py` | JSON detections and optional recognition-memory results |
| `/perception/emeet/tracks` | `std_msgs/msg/String` | `yolo_node.py` | JSON visible tracks with session-local ByteTrack IDs and bounded center history |
| `/perception/emeet/poses` | `std_msgs/msg/String` | `yolo_node.py` | JSON people and named keypoints |
| `/perception/emeet/status` | `std_msgs/msg/String` | `yolo_node.py` | JSON inference state, model, counters, and timing |
| `/perception/emeet/latency_ms` | `std_msgs/msg/Float32` | `yolo_node.py` | Source-frame age at processing time in milliseconds |

The JSON payloads use the ROS message header stamp and frame ID copied through
the pipeline. Recognition output is an observation with confidence and
freshness constraints, not an authorization decision.
Track IDs are temporary within one `tracking_session_id`; they are not face
identities or map-space object identifiers. Tracking is observational and has no
command or actuation path.

## Audio and Pi communications

| Topic | Type | Producer/consumer | Contract |
| --- | --- | --- | --- |
| `/station/audio` | `foxglove_msgs/msg/RawAudio` | `audio_node.py` | Explicitly started workstation microphone; PCM S16 mono |
| `/station/audio_status` | `std_msgs/msg/String` | `audio_node.py` | JSON capture state, sample rate, counters, and `recording:false` |
| `/station/audio/pi` | `foxglove_msgs/msg/RawAudio` | `pi_comms.py` | Pi microphone audio relayed over an operator-started SSH session |
| `/station/comms/request` | `std_msgs/msg/String` | gateway/UI to `pi_comms.py` | Enables or disables the bounded audio session |
| `/station/comms/status` | `std_msgs/msg/String` | `pi_comms.py` | JSON connection, capture, and transmit state |
| `/underbot/audio/mic` | `foxglove_msgs/msg/RawAudio` | `pi_audio_node.py` (publish) | Live Pi microphone stream (`pcm-s16`, default 16 kHz mono); rejects `.monitor` sources by default |
| `/underbot/audio/speaker` | `foxglove_msgs/msg/RawAudio` | `pi_audio_node.py` (subscribe) | Validated `pcm-s16` audio packets played through the Pi PulseAudio speaker sink |
| `/underbot/audio/control` | `std_msgs/msg/String` | client to `pi_audio_node.py` | JSON `{"mic_enabled": true/false, "speaker_enabled": true/false}` runtime stream toggle |
| `/underbot/audio/status` | `std_msgs/msg/String` | `pi_audio_node.py` (publish) | 1 Hz JSON mic/speaker states, selected devices, RMS level, packet/drop counters, and `recording:false` |

`pi_audio_device.py` runs on the Pi as an SSH-invoked capture/playback helper. It
is not a ROS node and does not store audio. `pi_audio_node.py` runs directly on
the Pi as the `underbot_pi_audio` ROS 2 node using PulseAudio (`pactl`, `parec`,
`paplay`) and never records audio to disk.

## Pi LiDAR and Kinect sensor nodes

| Topic | Type | Producer/consumer | Contract |
| --- | --- | --- | --- |
| `/underbot/lidar/scan` | `sensor_msgs/msg/LaserScan` | `pi_lidar_node.py` (publish) | 2D 360-degree scan in `lidar_scan_frame` (meters; `inf` for invalid/missing beams) |
| `/underbot/lidar/control` | `std_msgs/msg/String` | client to `pi_lidar_node.py` | JSON `{"enabled": true/false}` runtime scan toggle |
| `/underbot/lidar/status` | `std_msgs/msg/String` | `pi_lidar_node.py` (publish) | 1 Hz JSON scan state, driver, port, rate, valid beam count, and sector minimum distances |
| `/underbot/kinect/rgb/image_raw/compressed` | `sensor_msgs/msg/CompressedImage` | `pi_kinect_node.py` (publish) | JPEG RGB frames in `camera_optical_frame` |
| `/underbot/kinect/depth/image_raw` | `sensor_msgs/msg/Image` | `pi_kinect_node.py` (publish) | `16UC1` depth frames in millimeters (`camera_optical_frame`) |
| `/underbot/kinect/camera_info` | `sensor_msgs/msg/CameraInfo` | `pi_kinect_node.py` (publish) | Nominal pinhole intrinsics (`calibrated: false` in status until physically calibrated) |
| `/underbot/kinect/control` | `std_msgs/msg/String` | client to `pi_kinect_node.py` | JSON `{"enabled": true/false, "depth_enabled": true/false, "tilt_deg": -30..30}` |
| `/underbot/kinect/status` | `std_msgs/msg/String` | `pi_kinect_node.py` (publish) | 1 Hz JSON driver, FPS, center/zone depth summary, `calibrated: false`, and error state |

The Foxglove custom panel connects to loopback-only
`ws://127.0.0.1:18443/ws/stream`; `robot_station/voice_proxy.py` sends one
operator-recorded, bounded WebM clip as multipart `file` data to desktop Whisper
`POST /inference`. It returns the transcript to Foxglove, which publishes it on
the normal ROS AI request topic. The final grounded reply is sent as bounded JSON
`{"text":"..."}` to desktop Kokoro `POST /tts`; WAV bytes return to Foxglove for
playback. The bridge does not store audio, transcripts, or replies.
Foxglove places the resulting text on `/station/ai/request` and receives the
grounded reply on `/station/ai/response`. The Pi voice application publishes its own
`/underbot/user_speech`, `/underbot/response`, `/underbot/action_plan`, and
`/underbot/brain_status` topics in the Pi ROS graph; the Windows fleet bridge does
not currently relay those topics.

## Synthetic station and navigation topics

The demo publishers provide `/odom`, `/imu/data`, `/map`, `/plan`, synthetic
camera images, and related transforms for UI and planner testing. They are not
measured robot telemetry.

The navigation demo additionally uses:

| Topic | Type | Direction |
| --- | --- | --- |
| `/station/nav/goal` | `geometry_msgs/msg/PoseStamped` | Foxglove/UI to navigation demo |
| `/navigation/goal` | `geometry_msgs/msg/PoseStamped` | navigation demo visualization |
| `/navigation/costmap` | `nav_msgs/msg/OccupancyGrid` | navigation demo visualization |
| `/navigation/pointcloud` | `sensor_msgs/msg/PointCloud2` | navigation demo visualization |
| `/navigation/robot` | `visualization_msgs/msg/Marker` | navigation demo visualization |

Fleet mode adds namespaced `/navigation/<robot>/plan`,
`/navigation/<robot>/odom`, `/navigation/<robot>/robot_description`, and
`/station/nav/<robot>/goal` topics, plus `/navigation/team/labels`. These are
simulation-only interfaces.

Fleet manual control uses `/station/robot_1/cmd_vel` and
`/station/robot_2/cmd_vel` (`geometry_msgs/msg/Twist`). The selected robot moves
only while fresh requests arrive; requests expire after 0.35 seconds and remain
subject to the simulated map-footprint and inter-robot separation guards. A
manual request cancels any active coordinated route or team mission.

`/station/manual_location` is a `sensor_msgs/msg/NavSatFix` used only to display
an explicitly manual marker. It is not GPS and must never feed localization or
sensor fusion.

## Services and actions

The repository currently implements no custom ROS 2 services or actions. Longer
operations use correlated JSON request, status, and event topics. A future
physical navigation/manipulation interface may adopt standard ROS actions after
the hardware and cancellation contracts are defined.

## Interfaces still missing

- Physical base command/odometry/battery/fault adapter.
- Arm and gripper trajectory, measured joint-state, acknowledgement, and fault
  interfaces.
- Production LiDAR, IMU, encoder, and camera drivers and calibrated TF tree.
- Command arbitration between manual, navigation, learned-policy, and stop
  sources.
- Gazebo-to-ROS adapter using the same task-level command and state contract as
  the physical robot.
