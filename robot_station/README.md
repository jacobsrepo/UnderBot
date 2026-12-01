# UnderBot Foxglove station

Prepared for ROS 2 Jazzy and the Pi at `100.123.136.69` (`underbot`).
The Pi currently has no hardware attached. Live mode publishes station status
only; missing cameras, IMU, odometry, map and perception remain missing.

## Windows viewer

1. Install the `UnderBot Control Station` extension from `../robot-station-extension`:
   `npm ci`, then `npm run local-install`. Restart Foxglove.
   Local extensions require a Foxglove developer seat.
2. Import `underbot-station.json` using Foxglove's layout menu.
3. Open a Foxglove WebSocket connection to `ws://100.123.136.69:8765`.

The layout has a camera view, an annotated perception view, a top-down room map
with the `/plan` path overlay, and a custom controls/telemetry/chat panel. The
panel sends each typed question to Qwen in LM Studio for text-or-camera routing.
The push-to-talk adapter sends operator-recorded audio to desktop Whisper, routes
the transcript through the same ROS chat path, and plays the Kokoro WAV reply.
See `AI_CHAT.md` for limits and setup.
L/R/U/D is assumed to mean pan/tilt controls for one camera. Add more Image panels
if the hardware design instead has four cameras.

## Topic contract

| Topic | ROS 2 type | Producer / purpose |
|---|---|---|
| `/camera/image/compressed` | `sensor_msgs/msg/CompressedImage` | Camera driver, JPEG/PNG |
| `/perception/annotated/compressed` | `sensor_msgs/msg/CompressedImage` | YOLO adapter renders boxes, labels and pose skeletons onto the matching frame |
| `/imu/data` | `sensor_msgs/msg/Imu` | Fused valid quaternion; covariance[0] = -1 means no orientation |
| `/odom` | `nav_msgs/msg/Odometry` | Actual measured speed; UI displays hypot(vx, vy) |
| `/map` | `nav_msgs/msg/OccupancyGrid` | SLAM/map server, transient-local durability |
| `/plan` | `nav_msgs/msg/Path` | Nav2 global path, not a claim of mathematical optimality |
| `/scan` | `sensor_msgs/msg/LaserScan` | Optional LiDAR |
| `/tf`, `/tf_static` | `tf2_msgs/msg/TFMessage` | Correct map/odom/base/sensor transforms |
| `/station/status` | `std_msgs/msg/String` | JSON heartbeat, gateway publishes twice per second |
| `/station/cmd_vel` | `geometry_msgs/msg/Twist` | Requested F/B or L/R turning; optional strafe in settings |
| `/station/camera_cmd` | `geometry_msgs/msg/Twist` | Pan angular.z, tilt angular.y velocity requests |
| `/station/camera/request` | `std_msgs/msg/String` | Camera ON/OFF; OFF releases capture and idles inference |
| `/station/comms/request` | `std_msgs/msg/String` | JSON `{"enabled":true}` or false |
| `/station/ai/request` | `std_msgs/msg/String` | JSON `{"id":"unique-id","text":"question"}`; Qwen selects text or vision, while optional `vision` remains a testing override |
| `/station/ai/response` | `std_msgs/msg/String` | JSON reply correlated by ID with `model`, `ok`, and `text` |

AI chat is a transport interface to the Qwen model already installed in LM
Studio on `AMBRO_PC`. The gateway calls its OpenAI-compatible endpoint over
Tailscale. No API keys belong in the layout, extension, or Git. Chat has no
motor-command path.

The comms buttons control the separate bounded ROS audio relay. Push-to-talk robot
voice uses the local `voice_proxy.py` connection to desktop Whisper/Kokoro and is
independent of `/station/comms/request`.

## Raspberry Pi setup

On Windows, run `./deploy-pi.ps1` from this folder. Optional parameters are
`-RobotUser underbot -RobotAddress 100.123.136.69`. Verify the Pi's host-key
fingerprint when SSH first prompts. Passwords are entered only in the terminal.
This copies the backend files and runs the installer; it needs sudo for apt.

Alternatively, copy this directory to the Pi, then run
`bash setup_pi.sh 100.123.136.69`. This installs the bridge
from the existing ROS apt repository and creates a systemd **user** service.
It binds to the specified Tailscale address, with only station request topics
allowed for client publishing. Stop with `systemctl --user stop underbot-station`.
Inspect with `journalctl --user -u underbot-station -f`.

For manual launch in a sourced Jazzy shell:

```sh
python3 start.py --address 100.123.136.69
```

## Separate synthetic demo

On Windows, install Pixi, open a terminal in this folder, and run:

```powershell
pixi run demo
# For the navigation layout and simulated navigation controls:
pixi run navigation
```

Keep that terminal running and connect Foxglove to `ws://127.0.0.1:8766`.
The first run downloads native ROS dependencies. Import `underbot-station.json`
after installing the extension. No Linux installation on Windows is needed.

The optional convenience launcher accepts your local install locations:

```powershell
./open-station.ps1 -FoxglovePath 'D:\Foxglove\Foxglove.exe' -PixiPath 'D:\Robotics\tools\pixi.exe'
./open-station.ps1 -NavigationDemo -FoxglovePath 'D:\Foxglove\Foxglove.exe' -PixiPath 'D:\Robotics\tools\pixi.exe'
./open-station.ps1 -Live -RobotAddress 100.123.136.69 -FoxglovePath 'D:\Foxglove\Foxglove.exe'
```

It uses this checkout's scripts and manifest. For a first install, prefer the
foreground `pixi run demo` command to see download progress and errors.

On Linux with ROS 2 Jazzy sourced and `ros-jazzy-foxglove-bridge` and
`python3-pil` installed:

```sh
python3 start.py --demo --port 8766
```

Connect the same layout to `ws://127.0.0.1:8766`. Domain 74 and localhost discovery
isolate the test publishers. The panel says SYNTHETIC DEMO, and both images are
watermarked. You can enable controls to move the test pose and watch odometry,
orientation and map position change. This is a kinematic UI test: there is no
collision physics, path following, SLAM or YOLO inference. The path and map are
fixed example data. Audio/AI still report not configured.

## Before attaching motors

The installed gateway has `hardware_enabled=false` and creates **no motor-output
publisher**. To integrate later, implement a reviewed controller adapter for
`/station/guarded_cmd_vel` and explicitly enable hardware on the gateway. Do not
connect the raw UI request topic directly to motor drivers. The gateway limits
planar speed to 0.2 m/s and yaw rate to 0.5 rad/s, rejects nonfinite values, and
outputs zero after 350 ms without a command. The motor controller itself must
also stop on stale commands or gateway failure, and retain its physical emergency
stop. UI stop is only a software zero command. Multi-operator arbitration and
Nav2/manual command arbitration must be added before sharing motor control.

The UI disables controls when its heartbeat is stale, starts disarmed, publishes
held commands at 10 Hz, and stops on release, lost pointer capture, window blur,
panel removal or visibility change. Review camera-axis conventions before adding
actuator hardware. Camera forwarding is not implemented in this gateway.

## Build / validation

Generate the desktop import layout with `python build_layout.py` (standard library only).
Run `python -m unittest test_gateway -v` in a sourced ROS
environment. Extension: `npm run build` and `npx tsc --noEmit`.

References: [Foxglove extensions](https://docs.foxglove.dev/docs/extensions),
[ROS bridge](https://docs.foxglove.dev/docs/fleet/bridge),
[layout import](https://docs.foxglove.dev/docs/visualization/layouts).
