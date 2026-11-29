# Agent guidance for UnderBot

UnderBot is an in-progress R09 mobile manipulator. Read `README.md`,
`docs/ARCHITECTURE.md`, `docs/STATUS.md`, and `docs/ROS_INTERFACES.md` before
changing runtime behavior. Read `docs/KNOWLEDGE_MODEL.md` before changing project
facts supplied to chat. `CONTRIBUTING.md` contains the validation commands
and current integration priorities.

## Project boundaries

- `models/r09/underbot_description` is the only active robot-description source
  of truth. Update its URDF/Xacro, limits, collision geometry, and inertial data
  rather than creating another robot model.
- The Raspberry Pi is the eventual high-level robot computer. Windows remains
  the development, Foxglove, training, PyBullet, and native Gazebo workstation.
- Native Gazebo currently uses Gazebo Transport and is isolated from the ROS 2
  station. Never describe Gazebo state as physical-robot state.
- The physical base, arm, gripper, and sensor adapters are not implemented.
  Hardware forwarding must remain disabled until the command, feedback,
  watchdog, limits, fault, and stop contracts are implemented and validated.
- Low-level controllers must enforce deadlines and safe stops independently of
  the Pi, ROS graph, user interface, and AI processes.

## Editing rules

- Preserve topic names, ROS message types, frames, units, QoS expectations, and
  JSON fields documented in `docs/ROS_INTERFACES.md`. Update every producer,
  consumer, test, and document together when an interface changes.
- Keep command requests separate from measured feedback. Label synthetic,
  manual, replayed, and physical data explicitly.
- Put reproducible source and configuration in Git. Keep credentials, database
  contents, face samples, recordings, downloaded models, virtual environments,
  generated simulation data, and machine caches out of Git.
- Do not add a top-level component unless it has a distinct maintained runtime
  responsibility. Historical files belong in Git history.
- Record durable architecture or interface choices in `docs/DECISIONS.md` and
  update `docs/STATUS.md` when implementation or validation status changes.
- Keep `ontology/underbot.ttl` limited to verified project facts. Never put
  credentials, personal profiles, recognition data, or live telemetry in it.

## Validation

Run checks appropriate to the edited component, then run `git diff --check` and
inspect the final diff. Simulation tests establish software behavior only; they
do not establish physical capability or safety.
