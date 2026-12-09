"""Lightweight COCO-17 pose Sitting & Posture Classifier (zero extra neural networks).

Evaluates per-person keypoints already extracted by `yolo11n-pose.pt` to classify each
tracked student observation into:
- `sitting_good`: seated upright with attentive head alignment
- `head_down`: seated/desk slouch with head dropped below shoulder line
- `slouching`: excessive lateral/forward torso lean
- `standing`: full-height standing posture (long hip-to-knee vertical extension or tall bbox aspect)

Aggregates per-track observations over a lecture session to compute `sitting_good_pct` (0..100).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

# COCO-17 keypoint indices:
# 0: nose, 1: l_eye, 2: r_eye, 3: l_ear, 4: r_ear,
# 5: l_shoulder, 6: r_shoulder, 7: l_elbow, 8: r_elbow, 9: l_wrist, 10: r_wrist,
# 11: l_hip, 12: r_hip, 13: l_knee, 14: r_knee, 15: l_ankle, 16: r_ankle


@dataclass
class PostureTrackStats:
    good_frames: int = 0
    slouch_frames: int = 0
    head_down_frames: int = 0
    standing_frames: int = 0
    unknown_frames: int = 0
    last_label: str = "unknown"

    @property
    def valid_frames(self) -> int:
        return self.good_frames + self.slouch_frames + self.head_down_frames + self.standing_frames


@dataclass
class SittingClassifier:
    """Rule-based COCO-17 classroom sitting & posture analyzer."""

    min_kp_conf: float = 0.30
    max_upright_tilt_deg: float = 28.0
    min_head_above_shoulder_ratio: float = 0.12
    standing_thigh_to_torso_ratio: float = 0.78
    standing_bbox_hw_ratio: float = 2.35
    tracks: Dict[int, PostureTrackStats] = field(default_factory=dict)

    def reset(self) -> None:
        self.tracks.clear()

    def _kp(self, pose: Optional[np.ndarray], idx: int) -> Optional[Tuple[float, float]]:
        if pose is None or len(pose) <= idx:
            return None
        pt = pose[idx]
        if len(pt) < 2:
            return None
        conf = float(pt[2]) if len(pt) >= 3 else 1.0
        x, y = float(pt[0]), float(pt[1])
        if conf < self.min_kp_conf or x <= 0.0 or y <= 0.0:
            return None
        return (x, y)

    def _midpoint(self, a: Optional[Tuple[float, float]], b: Optional[Tuple[float, float]]) -> Optional[Tuple[float, float]]:
        if a is not None and b is not None:
            return (0.5 * (a[0] + b[0]), 0.5 * (a[1] + b[1]))
        return a if a is not None else b

    def classify_single(
        self,
        pose: Optional[np.ndarray],
        bbox: Optional[Sequence[float]] = None,
    ) -> Tuple[str, Dict[str, Any]]:
        """Classify a single student detection into `sitting_good`, `head_down`, `slouching`, `standing`, or `unknown`."""
        l_sh = self._kp(pose, 5)
        r_sh = self._kp(pose, 6)
        sh_mid = self._midpoint(l_sh, r_sh)

        nose = self._kp(pose, 0)
        eyes_mid = self._midpoint(self._kp(pose, 1), self._kp(pose, 2))
        ears_mid = self._midpoint(self._kp(pose, 3), self._kp(pose, 4))
        head_pt = nose or eyes_mid or ears_mid

        l_hip = self._kp(pose, 11)
        r_hip = self._kp(pose, 12)
        hip_mid = self._midpoint(l_hip, r_hip)

        l_knee = self._kp(pose, 13)
        r_knee = self._kp(pose, 14)
        knee_mid = self._midpoint(l_knee, r_knee)

        bbox_w = 0.0
        bbox_h = 0.0
        if bbox is not None and len(bbox) >= 4:
            bbox_w = max(0.0, float(bbox[2]) - float(bbox[0]))
            bbox_h = max(0.0, float(bbox[3]) - float(bbox[1]))

        if sh_mid is None:
            # Bbox-only fallback when occluded by front desks
            if bbox_w > 10.0 and bbox_h > 10.0:
                hw = bbox_h / bbox_w
                if hw >= self.standing_bbox_hw_ratio:
                    return "standing", {"source": "bbox_only", "hw_ratio": round(hw, 2)}
                return "sitting_good", {"source": "bbox_only", "hw_ratio": round(hw, 2)}
            return "unknown", {"source": "insufficient_keypoints"}

        shoulder_span = (
            float(math.hypot(l_sh[0] - r_sh[0], l_sh[1] - r_sh[1]))
            if (l_sh is not None and r_sh is not None)
            else max(20.0, bbox_w * 0.45)
        )
        scale_ref = max(16.0, shoulder_span)

        # 1. Check standing via hip->knee vertical extension relative to torso, or tall narrow bbox
        torso_len: Optional[float] = None
        tilt_deg: float = 0.0
        if hip_mid is not None:
            dx = sh_mid[0] - hip_mid[0]
            dy = hip_mid[1] - sh_mid[1]  # positive when shoulders are above hips
            torso_len = max(12.0, float(math.hypot(dx, dy)))
            if dy <= 4.0:
                tilt_deg = 90.0
            else:
                tilt_deg = float(math.degrees(math.atan2(abs(dx), dy)))

            if knee_mid is not None and dy > 10.0:
                thigh_vertical = knee_mid[1] - hip_mid[1]
                if (thigh_vertical / torso_len) >= self.standing_thigh_to_torso_ratio:
                    return "standing", {
                        "source": "pose_thigh_extension",
                        "tilt_deg": round(tilt_deg, 1),
                    }

        if knee_mid is not None and bbox_w > 10.0 and (bbox_h / bbox_w) >= self.standing_bbox_hw_ratio:
            return "standing", {"source": "bbox_aspect", "hw_ratio": round(bbox_h / bbox_w, 2)}

        # 2. Head-drop check (head dropped onto or below shoulder line -> sleeping / head_down)
        if head_pt is not None:
            # In image coords, smaller y is higher up. `sh_mid.y - head_pt.y` is positive when head is above shoulders.
            head_lift_ratio = (sh_mid[1] - head_pt[1]) / scale_ref
            if head_lift_ratio < self.min_head_above_shoulder_ratio:
                return "head_down", {
                    "source": "head_shoulder_ratio",
                    "head_lift_ratio": round(head_lift_ratio, 3),
                }

        # 3. Torso lean / shoulder roll slouch check
        if hip_mid is not None and tilt_deg > self.max_upright_tilt_deg:
            return "slouching", {"source": "torso_tilt", "tilt_deg": round(tilt_deg, 1)}

        if l_sh is not None and r_sh is not None and shoulder_span > 12.0:
            shoulder_roll_deg = float(math.degrees(math.atan2(abs(l_sh[1] - r_sh[1]), max(1.0, abs(l_sh[0] - r_sh[0])))))
            if shoulder_roll_deg > 24.0:
                return "slouching", {"source": "shoulder_roll", "roll_deg": round(shoulder_roll_deg, 1)}

        return "sitting_good", {"source": "pose_upright", "tilt_deg": round(tilt_deg, 1)}

    def update(
        self,
        track_id: int,
        pose: Optional[np.ndarray],
        bbox: Optional[Sequence[float]] = None,
    ) -> Dict[str, Any]:
        label, meta = self.classify_single(pose, bbox=bbox)
        st = self.tracks.setdefault(int(track_id), PostureTrackStats())
        st.last_label = label
        if label == "sitting_good":
            st.good_frames += 1
        elif label == "slouching":
            st.slouch_frames += 1
        elif label == "head_down":
            st.head_down_frames += 1
        elif label == "standing":
            st.standing_frames += 1
        else:
            st.unknown_frames += 1

        return {"track_id": int(track_id), "posture": label, **meta}

    def update_batch(
        self,
        students: Sequence[Tuple[int, Optional[Sequence[float]], Optional[np.ndarray]]],
    ) -> List[Dict[str, Any]]:
        return [self.update(tid, pose, bbox=sbox) for tid, sbox, pose in students]

    def summary(self) -> Dict[str, Any]:
        total_good = sum(t.good_frames for t in self.tracks.values())
        total_slouch = sum(t.slouch_frames for t in self.tracks.values())
        total_head_down = sum(t.head_down_frames for t in self.tracks.values())
        total_standing = sum(t.standing_frames for t in self.tracks.values())
        total_valid = total_good + total_slouch + total_head_down + total_standing

        good_pct = round(100.0 * total_good / total_valid, 2) if total_valid > 0 else 0.0
        return {
            "tracked_students": len(self.tracks),
            "valid_observations": total_valid,
            "sitting_good_pct": good_pct,
            "breakdown": {
                "sitting_good": total_good,
                "slouching": total_slouch,
                "head_down": total_head_down,
                "standing": total_standing,
            },
        }
