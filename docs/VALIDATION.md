# Validation status

## Verified locally

- The active R09 portable URDF imports into PyBullet and passes its model,
  gripper-coupling, limit, and fixed-base tests.
- Native Windows Gazebo Harmonic loads R09 and runs headless physics.
- Gazebo joint controls move simulated joints and report measured state.
- Coordinated arm targets, bounded position inverse kinematics, demonstration
  validation, and replay logic pass the local automated tests.
- The ROS/Foxglove station publishes ROS 2 demo topics and accepts its bounded
  station command topic.
- The R09 fleet loader, planner, namespaced frames, collision guards, mission
  execution, cancellation, and deadlines pass 17 automated tests.
- The optional ByteTrack path loads its checked-in tracker configuration and publishes
  synchronized camera, annotation, detection, track, and pose messages. A
  20-second live check received 300 camera frames and 65 fully synchronized
  perception sets with tracking enabled. Twenty focused tracking/world-state
  tests pass.
- After removing incompatible Windows OpenMP paths, a person-visible 15-second
  check received 223 camera frames and 31 synchronized perception sets with one
  stable active track. Processing continued beyond 100 tracked frames without
  another native-runtime abort.
- Security-patched certifi 2026.10.18, filelock 4.2.1, Pillow 13.0.0, and
  setuptools 84.1.0 install and import in an isolated Windows environment.
  Pillow 13.0.0 also publishes a CPython 3.12 manylinux ARM64 wheel compatible
  with the Pi platform.

## Not yet validated

- Physical motor, arm, gripper, T12, LiDAR, encoder, or emergency-stop control.
- Gazebo-to-ROS integration for the current native Windows world.
- Payload, torque, balance, grasp robustness, self-collision, friction, backlash,
  or sim-to-real accuracy.
- A repeatable contact-only pick-and-place. The assisted Gazebo task completes,
  but its detachable grasp constraint is deliberately reported as nonphysical.
  No imitation-learning policy has been trained.
- Multi-person track stability, crossing-person ID switches, moving-camera
  behavior, and Raspberry Pi tracking throughput.
- Installation, `pip check`, and memory verification of the revised dependency
  pins on the Raspberry Pi.

Passing software tests means the interfaces behave as specified; it does not
establish real-robot safety or performance.
