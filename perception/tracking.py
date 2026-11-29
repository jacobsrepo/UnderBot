"""Bounded session-local metadata for currently visible object tracks."""

from collections import deque
import math
import uuid


class TrackHistory:
    """Keep bounded histories for visible, session-local tracking IDs.

    A tracking ID links detections across nearby frames. It is not a person's
    identity and must not be treated as stable after this process restarts.
    """

    def __init__(
        self, history_limit=8, retention_frames=12, max_tracks=200, session_id=None
    ):
        if history_limit < 1 or retention_frames < 1 or max_tracks < 1:
            raise ValueError("Tracking bounds must be positive")
        self.history_limit = history_limit
        self.retention_frames = retention_frames
        self.max_tracks = max_tracks
        self.session_id = session_id or str(uuid.uuid4())
        self.frame = 0
        self.state = {}

    def update(self, detections):
        """Add bounded metadata without emitting predictions for missing tracks."""
        self.frame += 1
        visible = []
        for detection in detections:
            track_id = detection.get("track_id")
            if (
                isinstance(track_id, bool)
                or not isinstance(track_id, int)
                or track_id < 0
            ):
                continue
            box = detection.get("xyxy")
            if (
                not isinstance(box, list)
                or len(box) != 4
                or not all(
                    isinstance(value, (int, float)) and math.isfinite(value)
                    for value in box
                )
            ):
                continue
            center = [round((box[0] + box[2]) / 2, 2), round((box[1] + box[3]) / 2, 2)]
            item = self.state.get(track_id)
            if item is None:
                item = {
                    "first_frame": self.frame,
                    "last_frame": 0,
                    "visible_frames": 0,
                    "consecutive": 0,
                    "centers": deque(maxlen=self.history_limit),
                }
                self.state[track_id] = item
            item["consecutive"] = (
                item["consecutive"] + 1 if item["last_frame"] == self.frame - 1 else 1
            )
            item["last_frame"] = self.frame
            item["visible_frames"] += 1
            item["centers"].append(center)
            enriched = dict(detection)
            enriched.update(
                {
                    "track_age_frames": self.frame - item["first_frame"] + 1,
                    "visible_frames": item["visible_frames"],
                    "consecutive_visible_frames": item["consecutive"],
                    "center_history": list(item["centers"]),
                }
            )
            visible.append(enriched)

        expired = [
            track_id
            for track_id, item in self.state.items()
            if self.frame - item["last_frame"] > self.retention_frames
        ]
        for track_id in expired:
            del self.state[track_id]
        if len(self.state) > self.max_tracks:
            keep = sorted(
                self.state, key=lambda key: self.state[key]["last_frame"], reverse=True
            )[: self.max_tracks]
            self.state = {key: self.state[key] for key in keep}
        return visible
