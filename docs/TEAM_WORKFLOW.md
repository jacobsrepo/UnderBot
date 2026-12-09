# Team workflow

All current project members have write access to the UnderBot repository. Work
on a branch and open a pull request; do not push directly to `main`.

## Starting a task

1. Create or claim a GitHub issue with an outcome and repeatable acceptance checks.
2. Update your local `main`:

   ```text
   git switch main
   git pull --ff-only origin main
   ```

3. Create a short-lived branch, such as `feature/pi-boot-services`,
   `feature/stm32-watchdog`, `feature/r09-inertia-calibration`, or
   `fix/camera-reconnect`.
4. Keep the change focused on one issue. Push the branch and open a draft pull
   request early when another subsystem depends on it.

The active R09 description in `models/r09/underbot_description` is shared by
the physical, simulation, Pi, and station work. Do not create a subsystem copy.
Changes to ROS interfaces must update every producer, consumer, test, and
`docs/ROS_INTERFACES.md` in the same pull request.

## Review and weekly integration

Pull requests may be prepared throughout the week. Before the weekly meeting:

- the author completes the pull-request checklist;
- automated checks pass;
- at least one teammate reviews the change;
- unresolved review conversations are addressed;
- hardware results identify the exact hardware and measurements used.

During the meeting, the integrator reviews ready pull requests, confirms
cross-subsystem effects, and merges accepted work. GitHub deletes merged
branches automatically. Urgent fixes can use the same review process outside
the meeting.

## Component boundaries

| Area | Primary paths |
| --- | --- |
| Raspberry Pi, ROS 2, AI, camera and audio | `robot_station/`, `perception/` |
| R09 model and physical parameters | `models/r09/underbot_description/` |
| Gazebo and PyBullet | `simulation/` |
| Navigation and fleet planning | `navigation/`, fleet modules in `robot_station/` |
| Foxglove controls and layouts | `robot-station-extension/`, layout builders |
| STM32 firmware and its serial frames | `firmware/stm32/` |
| Shared contracts and project state | `docs/`, `ontology/underbot.ttl` |

STM32 firmware lives in `firmware/stm32/` (Nucleo-F446RE, STM32CubeIDE + HAL).
Its first module streams measured MPU-6050 IMU telemetry in a versioned serial
frame. Before any actuator command is implemented, the Pi and firmware owners
must define the versioned command, acknowledgement, deadline, fault, limit,
cancellation, and safe-stop contract.

## Repository hygiene

Never commit credentials, private configuration, databases, face samples,
recordings, downloaded models, virtual environments, or generated runtime data.
Large required binary assets need an explicit review before entering Git.
