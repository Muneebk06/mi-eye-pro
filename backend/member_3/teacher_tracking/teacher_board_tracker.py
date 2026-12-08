"""Standalone teacher zone, movement duration, and whiteboard activity tracker."""

from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import numpy as np

from .board_activity_tracker import BoardActivityTracker
from .board_detector import BoardDetector
from .config import TeacherTrackingConfig
from .duration_tracker import DurationTracker
from .zone_detector import ZoneDetector


class TeacherBoardTracker:
    """Plug-in tracker taking `(person_id, bbox, pose, frame, timestamp)` per frame.

    Tracking continuity & re-selection behavior:
    - First non-None `person_id` starts the session.
    - If tracker ID changes mid-session (e.g., BoT-SORT ID switch after occlusion),
      session durations and event history are preserved and a `track_id_changed` event
      is emitted; only an explicit `.reset()` clears accumulated session totals.
    - Temporary loss of detection (`bbox=None`) keeps accumulated durations intact while
      logging a `teacher_lost` event after `loss_grace_sec`.
    """

    def __init__(
        self,
        config_path: Union[str, Path],
        config: Optional[TeacherTrackingConfig] = None,
    ) -> None:
        self.config_path = Path(config_path)
        self.cfg = config or TeacherTrackingConfig()

        self.zone_detector = ZoneDetector(
            self.config_path,
            zone_priority=self.cfg.zone_priority,
            min_confidence=self.cfg.pose_min_confidence,
        )
        self.duration_tracker = DurationTracker()
        self.board_detector = BoardDetector(
            self.config_path,
            min_confidence=self.cfg.pose_min_confidence,
            reach_threshold=self.cfg.board_reach_threshold,
        )
        self.activity_tracker = BoardActivityTracker(
            confirmation_time=self.cfg.board_confirmation_time,
            max_gap_sec=self.cfg.board_max_gap_sec,
        )

        self.person_id: Optional[int] = None
        self.last_bbox: Optional[Tuple[float, float, float, float]] = None
        self.last_seen_timestamp: Optional[float] = None
        self.previous_zone: Optional[str] = None
        self.previous_board_usage: Optional[bool] = None
        self.teacher_missing: bool = False
        self.events: List[Dict[str, Any]] = []

    def reset(self) -> None:
        """Explicitly clear session identity, durations, board state, and events."""
        self.person_id = None
        self.last_bbox = None
        self.last_seen_timestamp = None
        self.previous_zone = None
        self.previous_board_usage = None
        self.teacher_missing = False
        self.events = []
        self.duration_tracker.reset()
        self.activity_tracker.reset()

    def _emit_event(
        self,
        new_events: List[Dict[str, Any]],
        event_type: str,
        timestamp: float,
        **details: Any,
    ) -> None:
        event = {"type": event_type, "timestamp": round(float(timestamp), 3), **details}
        self.events.append(event)
        new_events.append(event)

    def match_teacher_track(
        self,
        tracks: Sequence[Tuple[int, Sequence[float], Optional[np.ndarray]]],
        frame_shape: Tuple[int, ...],
        timestamp: float,
    ) -> Tuple[Optional[int], Optional[Sequence[float]], Optional[np.ndarray]]:
        """Keep `self.person_id` if present, or reacquire closest track near `self.last_bbox`."""
        if self.person_id is not None:
            for tid, bbox, pose in tracks:
                if tid == self.person_id:
                    return tid, bbox, pose

        if (
            self.last_bbox is None
            or self.last_seen_timestamp is None
            or not tracks
            or (timestamp - self.last_seen_timestamp) > self.cfg.loss_grace_sec
        ):
            return self.person_id, None, None

        fh, fw = frame_shape[:2]
        diag = float(np.hypot(fw, fh))
        max_dist = self.cfg.max_reacquire_dist_ratio * max(1.0, diag)

        lcx = 0.5 * (self.last_bbox[0] + self.last_bbox[2])
        lcy = 0.5 * (self.last_bbox[1] + self.last_bbox[3])

        best_match: Optional[Tuple[float, int, Sequence[float], Optional[np.ndarray]]] = None
        for tid, bbox, pose in tracks:
            cx = 0.5 * (float(bbox[0]) + float(bbox[2]))
            cy = 0.5 * (float(bbox[1]) + float(bbox[3]))
            dist = float(np.hypot(cx - lcx, cy - lcy))
            if dist <= max_dist and (best_match is None or dist < best_match[0]):
                best_match = (dist, tid, bbox, pose)

        if best_match is not None:
            _, tid, bbox, pose = best_match
            return tid, bbox, pose

        return self.person_id, None, None

    def update(
        self,
        person_id: Optional[int],
        bbox: Optional[Sequence[float]],
        pose: Optional[np.ndarray],
        frame: np.ndarray,
        timestamp: float,
    ) -> Dict[str, Any]:
        """Update teacher zone dwell durations, board usage status, and session events."""
        ts = float(timestamp)
        new_events: List[Dict[str, Any]] = []

        if person_id is not None:
            if self.person_id is None:
                self.person_id = person_id
            elif self.person_id != person_id:
                old_id = self.person_id
                self.person_id = person_id
                self._emit_event(
                    new_events,
                    "track_id_changed",
                    ts,
                    old_person_id=old_id,
                    new_person_id=person_id,
                )

        position = None
        position_source = "unknown"
        current_zone = "unknown"
        raw_board_status = "unknown"

        valid_bbox = bbox is not None and len(bbox) >= 4 and float(bbox[2]) > float(bbox[0]) and float(bbox[3]) > float(bbox[1])
        if valid_bbox:
            self.last_bbox = (float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3]))
            self.last_seen_timestamp = ts
            if self.teacher_missing:
                self.teacher_missing = False
                self._emit_event(new_events, "teacher_recovered", ts, person_id=self.person_id)

            position, position_source = self.zone_detector.get_position(pose, bbox)
            current_zone = self.zone_detector.detect_zone(position, frame)
            raw_board_status = self.board_detector.detect(pose, frame)
        else:
            missing_elapsed = 0.0 if self.last_seen_timestamp is None else (ts - self.last_seen_timestamp)
            if not self.teacher_missing and self.last_seen_timestamp is not None and missing_elapsed > self.cfg.loss_grace_sec:
                self.teacher_missing = True
                self._emit_event(new_events, "teacher_lost", ts, person_id=self.person_id)

        self.duration_tracker.update(current_zone, ts)

        if self.previous_zone is not None and current_zone != self.previous_zone:
            self._emit_event(
                new_events,
                "zone_changed",
                ts,
                from_zone=self.previous_zone,
                to_zone=current_zone,
            )
        self.previous_zone = current_zone

        board_status = self.activity_tracker.update(raw_board_status, ts)
        if board_status == "board_usage_detected":
            board_usage: Optional[bool] = True
        elif board_status == "no_interaction_evidence":
            board_usage = False
        else:
            board_usage = None

        if board_usage is True and self.previous_board_usage is not True:
            self._emit_event(new_events, "board_usage_start", ts, person_id=self.person_id)
        elif self.previous_board_usage is True and board_usage is not True:
            self._emit_event(new_events, "board_usage_end", ts, person_id=self.person_id)
        self.previous_board_usage = board_usage

        return {
            "person_id": self.person_id,
            "timestamp": ts,
            "position": position,
            "position_source": position_source,
            "current_zone": current_zone,
            "board_usage": board_usage,
            "board_status": board_status,
            "raw_board_status": raw_board_status,
            "zone_durations": self.duration_tracker.get_durations(),
            "zone_percentages": self.duration_tracker.get_percentages(),
            "total_duration": self.duration_tracker.get_total_duration(),
            "events": list(self.events),
            "new_events": new_events,
        }

    def draw_zones(self, frame: np.ndarray) -> np.ndarray:
        """Render calibrated classroom zones onto `frame`."""
        return self.zone_detector.draw_zones(frame)

    def get_summary(self) -> Dict[str, Any]:
        """Return aggregated session report suitable for JSON serialization."""
        return {
            "person_id": self.person_id,
            "config_path": str(self.config_path.name),
            "durations": self.duration_tracker.get_durations(round_digits=3),
            "percentages": self.duration_tracker.get_percentages(),
            "total_duration": round(self.duration_tracker.get_total_duration(), 3),
            "event_count": len(self.events),
            "events": list(self.events),
        }
