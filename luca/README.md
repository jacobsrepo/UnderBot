# L.U.C.A. — Raspberry Pi 5 Touchscreen Kiosk, Voice AI & Kinect v2 Runtime

L.U.C.A. is the interactive station runtime running on the Raspberry Pi 5 touchscreen kiosk (`1280x800` HDMI + USB touch + Kinect v2 RGB/depth/microphone array).

## Directory Layout

- `ai/kinect_ai_node.py` — Main ROS 2 AI node (`underbot-ai.service`): consumes Kinect v2 camera/depth frames, runs YuNet/SFace face detection/recognition backed by PostgreSQL, exposes LM Studio tool-calling (`DB_TOOLS`), streams NDJSON responses (`:8083`), and provides smart-home control (self-healing Tapo/Kasa LAN/MAC rediscovery) plus camera service control (`control_cameras`).
- `ai/servo_pi5.py` — Raspberry Pi 5 servo helper using `lgpio` (`/dev/gpiochip4`).
- `dashboard/server.py` — HTTP dashboard & WebGL2 kiosk frontend (`underbot-dashboard.service` on `:8000`): serves `/` (desktop station + live camera toggle) and `/face?kiosk=1` (fullscreen WebGL2 Parted Core clock + reactive Orb UI, `"Hey Luca"` wake-word gating, swipeable telemetry cards, and swipe-up quick-control pill).
- `voice/tts_server.py` — Kokoro TTS HTTP server (`:8082`).
- `ros2/underbot_kinect2/` — ROS 2 C++ node publishing Kinect v2 RGB, depth, and camera info topics using `libfreenect2`.
- `kiosk/` — Touchscreen kiosk launcher (`kiosk.sh`), Kinect USB mic selector (`select_kinect_mic.sh`), Xorg configuration (`xorg/99-vc4.conf`, `xorg/99-touch-rotate.conf`), and LightDM autologin session (`lightdm/50-luca-kiosk.conf`, `lightdm/luca-kiosk.desktop`).
- `services/` — Systemd unit definitions (`underbot-ai.service`, `underbot-dashboard.service`, `underbot-kinect2.service`).

## Key Capabilities

- **Fullscreen Kiosk Display (`/face?kiosk=1`):** Renders the WebGL2 **Parted Core** clock at native `1.0x` (`1280x800`) resolution on Pi 5 V3D GLES (`ANGLE`). Automatically morphs into the reactive Orb when woken with **"Hey Luca"** or tapped, then returns to the clock after answering.
- **Touch & Gesture Controls:** Left/right swipe cycles telemetry views (hold 15s before reverting to clock); swipe up from the bottom edge (or long-press) opens the hidden quick-control pill (`Mic`, `Cam On/Off`, `Light`, `Focus`, `Night`, `Dim`, `Orb`, `Reload`).
- **Camera Stop / Start:** `control_cameras` tool and UI toggles stop or start `underbot-kinect2.service` to save CPU while leaving the Kinect v2 USB microphone active for `"Hey Luca"`.
- **Self-Healing Smart Bulb Control:** Failed Tapo/Kasa connections trigger automatic LAN rediscovery (`192.168.0.255` + broadcast fallback), match by MAC/alias, retry immediately, and update PostgreSQL `smart_devices`.

## Configuration & Secrets (Kept Out of Git)

Runtime secrets and host-specific credentials live under `<PERCEPTION_DIR>/.private/` (gitignored) and environment variables in systemd units:

- **`.private/` files (never commit):** `robot.json` / `pgpass` (PostgreSQL DSN & email/API settings), `tapo.json` (TP-Link/Tapo credentials), `pc_wol.json` (Wake-on-LAN MAC & broadcast).
- **Environment variables:**
  - `LM_STUDIO_URL` / `LM_STUDIO_MODEL` (e.g. `http://<PC_HOST>:1234`)
  - `WHISPER_URL` (e.g. `http://<PC_HOST>:8081/inference`)
  - `TTS_URL` (e.g. `http://<PC_HOST>:8082/tts`)
  - `MEMORY_CONFIG`, `PERCEPTION_DIR`
  - `LUCA_PC_SSH` (`<USER>@<PC_HOST>`), `HA_URL`, `HA_TOKEN`
