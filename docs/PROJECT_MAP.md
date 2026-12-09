# Project map

`models/r09/underbot_description` is the single robot-description source of
truth. Both simulators and the fleet demo load that model. Earlier R08, compact
rover, FreeCAD, PCB, desktop-assistant, alternate ROS, and website snapshots were
removed from the active tree during repository cleanup; they remain recoverable
from Git history and the pre-cleanup backup.

## Runtime components

```text
R09 robot description
  |-- PyBullet model checks and dynamics
  |-- Gazebo physics, controls, and demonstrations
  |-- ROS/Foxglove station model and fleet visualization
  `-- Perception layout model

Camera/audio --> perception --> ROS topics --> station/Foxglove
Navigation demo ---------------------------> station/Foxglove
Gazebo controls --> Gazebo Transport (simulation only)
STM32 + MPU-6050 --> serial frames --> Pi bridge node (not written yet)
Physical controllers --> not integrated yet
```

The station publishes real ROS 2 topics even when their values come from demo
publishers. Gazebo currently runs as an isolated native Windows simulation and
does not publish those station ROS topics. The physical T12, arms, grippers, and
MCU do not yet share a validated command/feedback adapter with either simulator.

## Where to make a change

| If you need to change... | Start here |
| --- | --- |
| Robot links, joints, limits, collision or inertia | `models/r09/underbot_description/` |
| Foxglove controls or displayed station data | `robot-station-extension/src/` |
| ROS validation, AI routing or station status | `robot_station/gateway.py` |
| Camera capture or camera power control | `perception/camera_node.py` |
| YOLO detections, poses or tracking output | `perception/yolo_node.py` and `tracking.py` |
| Static navigation commands or routes | `robot_station/navigation_core.py` |
| Two-robot coordination | `robot_station/fleet_core.py` and `fleet_demo.py` |
| Gazebo arm motion or demonstrations | `simulation/gazebo/` |
| Fast URDF/dynamics checks | `simulation/pybullet/` |
| STM32 IMU collection or serial frames | `firmware/stm32/` |
| Facts supplied to local Qwen | `ontology/underbot.ttl` and `docs/KNOWLEDGE_MODEL.md` |

`docs/CODE_WALKTHROUGH.md` follows these files in runtime order and explains the
Python and ROS patterns used in them.

## Source, configuration, and generated files

- Python, TypeScript, Xacro/URDF, checked-in YAML/JSON configuration, and docs
  are maintained source.
- `pixi.toml`, `package.json`, and requirement files declare dependencies;
  corresponding lockfiles make an environment reproducible.
- Files under ignored `generated/`, `demonstrations/`, `.private/`, model-cache,
  database, and virtual-environment paths are local artifacts.
- Images and JSON committed under validation or documentation paths are evidence
  or examples. Update them only when the generating check is intentionally rerun.

## Source-of-truth rules

- Change robot geometry, limits, collisions, and inertias in the active R09
  package, then rerun both simulator checks.
- Keep local credentials and recognition data under ignored `.private` paths.
- Put reproducible source in Git; keep generated worlds, recordings, caches,
  virtual environments, and installed software outside Git.
- Add a new top-level component only when it has a distinct maintained runtime
  responsibility. Historical snapshots belong in Git history, not the live tree.
