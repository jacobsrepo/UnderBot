# Multi-object tracking plan

## Decision

Add bounded 2D multi-object tracking to the workstation perception pipeline as
an observational feature. Do not use tracks to command navigation, following,
or manipulation until calibrated depth, camera-to-body transforms, localization,
and a safety-reviewed controller are available.

The first implementation should use Ultralytics ByteTrack. The current EMEET
camera is stationary, inference runs on CPU, and Ultralytics is already a locked
dependency. ByteTrack adds temporal association without another appearance
model. Reevaluate the tracker when the camera moves with the physical robot.

## Implementation status

The optional ByteTrack baseline is implemented. `start.py --tracking` and the
combined fleet launcher enable it; direct inference without the flag retains the
previous independent-detection behavior. The ROS contract, bounded history,
pose association, AI world-state continuity, configuration, and unit tests are
in place. Live single-person validation is required before the validation gate
below is considered complete; crossing-person and moving-camera tests remain
future validation work.

The Windows runtime uses `tracking_assignment.py` for ByteTrack's small
assignment and Kalman operations. This avoids an incompatible OpenMP DLL conflict
between PyTorch and compiled NumPy/LAPACK or `lap` paths; the runtime safety check
is not suppressed.

## What tracking adds

Current detections are independent observations. A `person` in two consecutive
messages has no machine-readable relationship, and `class_id` identifies the
object category rather than a particular instance.

Tracking should add temporary IDs within one perception process so consumers can:

- keep labels visually stable in Foxglove;
- count distinct visible objects without counting every frame;
- estimate whether a visible object is stationary or moving in image space;
- associate short recognition gaps with the same person track;
- collect better sequences for later interaction and imitation-learning work.

Tracking does not supply identity, depth, 3D pose, map position, or proof that an
object remained present while occluded. IDs may change after occlusion and always
reset when the perception process restarts.

## Proposed ROS contract

Keep `/perception/emeet/objects` backward compatible. Add an optional `track_id`
to currently visible detections and publish a new
`/perception/emeet/tracks` `std_msgs/msg/String` topic with:

- `schema_version`, source header, image dimensions, and coordinate convention;
- a random `tracking_session_id` created at process startup;
- tracker name and configuration revision;
- visible tracks containing `track_id`, class, confidence, and pixel `xyxy`;
- track age and consecutive visible-frame count when locally available;
- optional image-plane center history, bounded to a short window.

Track IDs are unique only within `tracking_session_id`. Do not publish a predicted
box as a current observation when the detector did not see the object. Keep a
short internal lost-track buffer solely for association after brief occlusion.

The annotated image should show labels such as `person #7`. A recognized name may
be displayed alongside the temporary track, but face identity and track identity
remain separate fields with separate confidence and freshness rules.

## First implementation

1. Add an explicit `--tracking` option to `yolo_node.py`; keep it easy to disable
   while benchmarking and debugging.
2. Replace the object-model `predict` call with frame-by-frame `track(...,
   persist=True)` using a checked-in ByteTrack YAML file.
3. Feed the tracker detections down to confidence `0.10`, then preserve the
   current `0.35` publication and recognition threshold. This allows ByteTrack's
   low-confidence association pass without exposing weak observations as facts.
4. Start with a lost-track buffer of roughly six processed frames. At the current
   measured 2.5 inference frames per second, this is about 2.4 seconds; tune it
   from measured results rather than using a video-oriented default blindly.
5. Add bounded serialization, status fields, overlays, and the new ROS topic.
6. Let `WorldState` consume visible tracks for stable counts and short-term
   continuity, while retaining its existing timestamp and confidence checks.
7. Add the tracks topic to Foxglove for inspection. Do not add a command path.

Run only the object model in tracking mode. The pose model can keep using
independent inference; associate a pose to a visible person track by box overlap
for display and short-term context.

## Validation gate

Use short, explicitly recorded and ignored local test clips plus live tests. Cover
one person, crossing people, partial occlusion, leaving/re-entering, similar
objects, detector misses, and camera movement. Do not commit personal camera
recordings.

Accept the first version only when:

- IDs remain stable during an unobstructed ten-second sequence;
- short occlusions do not usually create duplicate live tracks;
- crossing people have a measured, documented ID-switch rate;
- stale frames and process restarts cannot renew old tracks;
- added tracker time is measured and the live result rate drops by no more than
  ten percent on the workstation;
- existing detection, recognition, AI world-state, and Foxglove behavior still
  works with tracking disabled.

## Later stages

For a moving robot camera, benchmark BoT-SORT camera-motion compensation against
ByteTrack. Add appearance ReID only if real test sequences show unacceptable ID
switches and the target compute can afford it. For following, navigation, or
grasping, add calibrated depth and transform detections into the robot/map frame;
then use a separate 3D state estimator with uncertainty and timeouts. A 2D tracker
must never be treated as that estimator.
