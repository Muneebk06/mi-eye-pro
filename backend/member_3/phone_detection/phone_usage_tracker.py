"""Standalone plug-in Student Phone Usage Detector for Member 3."""

from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import numpy as np

from .config import PhoneDetectionConfig
from .phone_association import (
    associate_phones_to_students,
    evaluate_pose_cues,
    valid_bbox,
)
from .phone_detector import PhoneCandidate, PhoneDetector
from .temporal_filter import TemporalPhoneFilter


class PhoneUsageDetector:
    """Self-contained student phone detector implementing `.update(person_id, bbox, pose, frame, timestamp)`.

    Designed to work completely standalone (with lazy pretrained `PhoneDetector` loading)
    or with precomputed `PhoneCandidate` lists passed into `update()` / `update_batch()`
    so multi-student frames run full-frame YOLO inference only once per frame.
    """

    def __init__(
        self,
        config: Optional[PhoneDetectionConfig] = None,
        detector: Optional[PhoneDetector] = None,
        model_path: Optional[Union[str, Path]] = None,
    ) -> None:
        self.cfg = config or PhoneDetectionConfig()
        self._detector = detector
        self._model_path = model_path
        self.temporal_filter = TemporalPhoneFilter(self.cfg)
        self.events_by_person: Dict[int, List[Dict[str, Any]]] = {}
        self.prev_usage_by_person: Dict[int, bool] = {}

    @property
    def detector(self) -> PhoneDetector:
        """Lazily initialize pretrained YOLO detector only when inference on raw frames is requested."""
        if self._detector is None:
            self._detector = PhoneDetector(config=self.cfg, model_path=self._model_path)
        return self._detector

    def reset(self, person_id: Optional[int] = None) -> None:
        """Reset temporal state and emitted events cleanly."""
        self.temporal_filter.reset(person_id)
        if person_id is None:
            self.events_by_person.clear()
            self.prev_usage_by_person.clear()
        else:
            self.events_by_person.pop(person_id, None)
            self.prev_usage_by_person.pop(person_id, None)

    def _finalize_student_step(
        self,
        person_id: int,
        timestamp: float,
        matched: Optional[PhoneCandidate],
        rejected_nearby: Optional[PhoneCandidate],
        pose_cue: Dict[str, Any],
    ) -> Dict[str, Any]:
        ts = float(timestamp)
        phone_detected = matched is not None

        # Unused desk phone discrimination: if pose wrists are confidently detected and clearly FAR from phone
        # (e.g., both hands holding pen/chin while phone sits stationary on desk edge), flag as uncertain rather than active use.
        unused_desk_suspected = bool(
            phone_detected
            and pose_cue["pose_available"]
            and not pose_cue["hand_near_phone"]
            and pose_cue["wrist_phone_dist_ratio"] is not None
            and pose_cue["wrist_phone_dist_ratio"] > self.cfg.hand_phone_dist_ratio * 1.25
        )

        positive_evidence = bool(phone_detected and not unused_desk_suspected)
        has_uncertain = bool((rejected_nearby is not None and not phone_detected) or unused_desk_suspected)
        raw_conf = float(matched.conf) if matched is not None else 0.0

        temporal = self.temporal_filter.update(
            person_id=person_id,
            has_positive_evidence=positive_evidence,
            confidence=raw_conf,
            timestamp=ts,
            has_uncertain_candidate=has_uncertain,
        )

        # Combine detection + pose confidence cleanly without inflating unconfirmed frames.
        combined_conf = raw_conf if phone_detected else float(temporal["smoothed_confidence"])
        if phone_detected and pose_cue["hand_near_phone"]:
            combined_conf = min(1.0, combined_conf * 1.08)

        phone_usage = bool(temporal["phone_usage"])
        prev_usage = self.prev_usage_by_person.get(person_id, False)
        history = self.events_by_person.setdefault(person_id, [])
        new_events: List[Dict[str, Any]] = []

        if phone_usage and not prev_usage:
            ev = {
                "type": "phone_usage_start",
                "person_id": person_id,
                "timestamp": round(ts, 3),
                "confidence": round(combined_conf, 4),
            }
            history.append(ev)
            new_events.append(ev)
        elif prev_usage and not phone_usage:
            ev = {
                "type": "phone_usage_end",
                "person_id": person_id,
                "timestamp": round(ts, 3),
                "confidence": round(combined_conf, 4),
            }
            history.append(ev)
            new_events.append(ev)

        if len(history) > self.cfg.max_events_per_student:
            del history[: len(history) - self.cfg.max_events_per_student]
        self.prev_usage_by_person[person_id] = phone_usage

        return {
            "person_id": person_id,
            "timestamp": ts,
            "phone_detected": phone_detected,
            "phone_usage": phone_usage,
            "confidence": round(float(combined_conf), 4),
            "status": temporal["status"],
            "matched_phone_bbox": list(matched.bbox) if matched is not None else None,
            "evidence": {
                "phone_detection": phone_detected,
                "hand_near_phone": bool(pose_cue["hand_near_phone"]),
                "hand_near_face": bool(pose_cue["hand_near_face"]),
                "pose_available": bool(pose_cue["pose_available"]),
                "pose_evidence": bool(pose_cue["pose_evidence"]),
                "unused_desk_suspected": unused_desk_suspected,
                "filter_passed": bool(matched.filter_passed) if matched is not None else (False if rejected_nearby else True),
                "filter_reason": matched.filter_reason if matched is not None else (rejected_nearby.filter_reason if rejected_nearby else "none"),
                "temporal_confirmation": bool(temporal["temporal_confirmation"]),
                "in_grace_period": bool(temporal["in_grace_period"]),
                "hits_in_window": int(temporal["hits_in_window"]),
            },
            "events": list(history),
            "new_events": new_events,
        }

    def update(
        self,
        person_id: int,
        bbox: Optional[Sequence[float]],
        pose: Optional[np.ndarray],
        frame: Optional[np.ndarray],
        timestamp: float,
        phone_detections: Optional[Sequence[PhoneCandidate]] = None,
    ) -> Dict[str, Any]:
        """Evaluate one student (`person_id`, `bbox`, optional `pose`, `frame`, `timestamp`)."""
        if not valid_bbox(bbox):
            pose_cue = evaluate_pose_cues(pose, bbox, None, self.cfg)
            return self._finalize_student_step(person_id, timestamp, None, None, pose_cue)

        if phone_detections is not None:
            candidates = list(phone_detections)
        elif frame is not None:
            candidates = self.detector.detect_in_person_crop(frame, bbox)
        else:
            candidates = []

        assigned = associate_phones_to_students([(person_id, bbox, pose)], candidates, self.cfg, only_passed_filters=True)
        if person_id in assigned:
            matched, pose_cue = assigned[person_id]
            return self._finalize_student_step(person_id, timestamp, matched, None, pose_cue)

        rejected_map = associate_phones_to_students(
            [(person_id, bbox, pose)],
            [c for c in candidates if not c.filter_passed],
            self.cfg,
            only_passed_filters=False,
        )
        rejected = rejected_map[person_id][0] if person_id in rejected_map else None
        pose_cue = evaluate_pose_cues(pose, bbox, None, self.cfg)
        return self._finalize_student_step(person_id, timestamp, None, rejected, pose_cue)

    def update_batch(
        self,
        students: Sequence[Tuple[int, Optional[Sequence[float]], Optional[np.ndarray]]],
        frame: np.ndarray,
        timestamp: float,
        phone_detections: Optional[Sequence[PhoneCandidate]] = None,
    ) -> Tuple[List[Dict[str, Any]], List[PhoneCandidate]]:
        """Process all tracked students in `frame` with 1-to-1 phone assignment and shared YOLO pass."""
        candidates = list(phone_detections) if phone_detections is not None else self.detector.detect_frame(frame)
        assigned = associate_phones_to_students(students, candidates, self.cfg, only_passed_filters=True)
        rejected_map = associate_phones_to_students(
            students,
            [c for c in candidates if not c.filter_passed],
            self.cfg,
            only_passed_filters=False,
        )

        outputs: List[Dict[str, Any]] = []
        for tid, sbox, pose in students:
            if tid in assigned:
                matched, pose_cue = assigned[tid]
                out = self._finalize_student_step(tid, timestamp, matched, None, pose_cue)
            else:
                rejected = rejected_map[tid][0] if tid in rejected_map else None
                pose_cue = evaluate_pose_cues(pose, sbox, None, self.cfg)
                out = self._finalize_student_step(tid, timestamp, None, rejected, pose_cue)
            outputs.append(out)
        return outputs, candidates

    def get_all_events(self) -> List[Dict[str, Any]]:
        """Return chronological list of confirmed phone usage events across all students."""
        merged = [ev for ev_list in self.events_by_person.values() for ev in ev_list]
        merged.sort(key=lambda e: (e["timestamp"], e["person_id"]))
        return merged
