# Simulation guide

UnderBot has two maintained Python simulation paths. Both use the active R09
robot description, but they answer different questions.

| Simulator | Folder | Best for | Main limitation |
| --- | --- | --- | --- |
| PyBullet | `pybullet/` | Fast model import, dynamics smoke checks, joint-limit tests | Fixed base; no robot driving or ROS connection |
| Gazebo Harmonic | `gazebo/` | Native Windows physics, arm controls, pick/place experiments, demonstration recording | Uses Gazebo Transport and is isolated from ROS 2 |

Start with PyBullet when changing URDF joints, inertias, limits, or meshes. Use
Gazebo when the task needs a world, object contact, coordinated arm commands, or
recorded simulated demonstrations.

Neither simulator proves that the physical robot is safe or capable. Estimated
mass, friction, damping, actuator strength, backlash, sensor noise, and contact
behavior must be measured and validated against hardware.

Read `pybullet/README.md` or `gazebo/README.md` for installation, commands, and
the exact validation boundary. Robot-description changes belong in
`models/r09/underbot_description/`, never in a simulator-specific copy.
