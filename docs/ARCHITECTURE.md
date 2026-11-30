# Architecture

The Raspberry Pi is the intended high-level computer. It owns perception,
planning, task sequencing, ROS publication, and the future hardware adapter. A
microcontroller or retained vendor controller must own time-critical actuation,
watchdogs, local limits, and stop behavior.

The primary Windows workstation provides development, Foxglove visualization,
PyBullet checks, and Gazebo simulation. A separate team workstation named
`AMBRO_PC` provides heavy LUCA inference through LM Studio, Whisper, and Kokoro
over Tailscale. Simulation commands never reach hardware.

The Raspberry Pi also hosts the browser dashboard intended for the robot's
seven-inch touchscreen. That dashboard and Foxglove are separate interfaces.
Foxglove keeps using `/station/ai/request` and `/station/ai/response`; its station
gateway calls the LM Studio OpenAI-compatible endpoint directly while preserving
the existing deterministic grounding and navigation validation.

## Interfaces

- ROS 2 and `foxglove_bridge` carry station telemetry and bounded station
  commands.
- HTTPS/HTTP over the private tailnet carries bounded AI requests between the
  station or Pi orchestration process and the desktop inference services.
- Gazebo Transport carries native Windows simulation commands and feedback.
- The physical-controller protocol is unresolved. It must eventually expose the
  same conceptual contract: bounded targets, measured state, acknowledgements,
  faults, cancellation, and a controller-owned timeout.

Imitation-learning demonstrations store observations separately from actions.
The current Gazebo recorder captures joint state, full arm targets, and available
object poses. It is infrastructure for collecting data, not a trained policy.
