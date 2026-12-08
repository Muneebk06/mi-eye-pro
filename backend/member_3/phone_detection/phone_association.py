"""1-to-1 spatial and pose-assisted student-to-phone association."""

from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from .config import PhoneDetectionConfig
from .phone_detector import PhoneCandidate


def valid_bbox(bbox: Optional[Sequence[float]]) -> bool:
    """Validate an xyxy bounding box cleanly."""
    if bbox is None or len(bbox) < 4:
        return False
    x1, y1, x2, y2 = (float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3]))
    return x2 > x1 and y2 > y1


def box_containment_ratio(inner_box: Sequence[float], outer_box: Sequence[float]) -> float:
    """Return fraction of `inner_box` area lying inside `outer_box`."""
    ix1 = max(float(inner_box[0]), float(outer_box[0]))
    iy1 = max(float(inner_box[1]), float(outer_box[1]))
    ix2 = min(float(inner_box[2]), float(outer_box[2]))
    iy2 = min(float(inner_box[3]), float(outer_box[3]))
    iw = max(0.0, ix2 - ix1)
    ih = max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0.0:
        return 0.0
    area = max(1.0, (float(inner_box[2]) - float(inner_box[0])) * (float(inner_box[3]) - float(inner_box[1])))
    return inter / area


def expand_person_bbox(bbox: Sequence[float], expand_ratio: float) -> Tuple[float, float, float, float]:
    """Expand person bounding box slightly to cover foreground desk/lap holding region."""
    x1, y1, x2, y2 = (float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3]))
    pw = x2 - x1
    ph = y2 - y1
    dx = pw * expand_ratio
    dy_top = ph * (expand_ratio * 0.5)
    dy_bot = ph * expand_ratio
    return (x1 - dx, y1 - dy_top, x2 + dx, y2 + dy_bot)


def _valid_kp(kp: Sequence[float], min_conf: float) -> bool:
    return float(kp[2]) >= min_conf and float(kp[0]) > 0.0 and float(kp[1]) > 0.0


def evaluate_pose_cues(
    pose: Optional[np.ndarray],
    person_bbox: Sequence[float],
    phone_bbox: Optional[Sequence[float]],
    cfg: PhoneDetectionConfig,
) -> Dict[str, Any]:
    """Evaluate supporting pose evidence without ever independently claiming phone usage."""
    if not valid_bbox(person_bbox):
        return {
            "pose_available": False,
            "hand_near_phone": False,
            "hand_near_face": False,
            "pose_evidence": False,
            "wrist_phone_dist_ratio": None,
        }

    x1, y1, x2, y2 = (float(person_bbox[0]), float(person_bbox[1]), float(person_bbox[2]), float(person_bbox[3]))
    scale = max(20.0, max(x2 - x1, y2 - y1))

    if pose is None or len(pose) < 11:
        return {
            "pose_available": False,
            "hand_near_phone": False,
            "hand_near_face": False,
            "pose_evidence": False,
            "wrist_phone_dist_ratio": None,
        }

    wrists = [pose[idx][:2] for idx in (9, 10) if _valid_kp(pose[idx], cfg.pose_min_conf)]
    if not wrists:
        return {
            "pose_available": False,
            "hand_near_phone": False,
            "hand_near_face": False,
            "pose_evidence": False,
            "wrist_phone_dist_ratio": None,
        }

    hand_near_face = False
    head_pts = [pose[idx][:2] for idx in (0, 1, 2, 3, 4) if len(pose) > idx and _valid_kp(pose[idx], cfg.pose_min_conf)]
    if head_pts:
        head_center = np.mean(head_pts, axis=0)
        sh_scale = scale * 0.45
        if _valid_kp(pose[5], cfg.pose_min_conf) and _valid_kp(pose[6], cfg.pose_min_conf):
            sh_scale = max(18.0, float(np.linalg.norm(pose[5][:2] - pose[6][:2])))
        for wpt in wrists:
            if float(np.linalg.norm(np.asarray(wpt) - head_center)) <= cfg.hand_face_dist_ratio * max(sh_scale, scale * 0.35):
                hand_near_face = True
                break

    hand_near_phone = False
    best_ratio: Optional[float] = None
    if phone_bbox is not None and valid_bbox(phone_bbox):
        px = 0.5 * (float(phone_bbox[0]) + float(phone_bbox[2]))
        py = 0.5 * (float(phone_bbox[1]) + float(phone_bbox[3]))
        p_center = np.array([px, py], dtype=np.float32)
        ratios = [float(np.linalg.norm(np.asarray(wpt) - p_center)) / scale for wpt in wrists]
        best_ratio = round(min(ratios), 4)
        hand_near_phone = min(ratios) <= cfg.hand_phone_dist_ratio

    pose_evidence = bool(hand_near_phone or (hand_near_face and phone_bbox is not None))
    return {
        "pose_available": True,
        "hand_near_phone": hand_near_phone,
        "hand_near_face": hand_near_face,
        "pose_evidence": pose_evidence,
        "wrist_phone_dist_ratio": best_ratio,
    }


def associate_phones_to_students(
    students: Sequence[Tuple[int, Optional[Sequence[float]], Optional[np.ndarray]]],
    phone_candidates: Sequence[PhoneCandidate],
    cfg: PhoneDetectionConfig,
    only_passed_filters: bool = True,
) -> Dict[int, Tuple[PhoneCandidate, Dict[str, Any]]]:
    """Perform strict 1-to-1 assignment so one phone is never assigned to multiple students."""
    pool = [c for c in phone_candidates if (c.filter_passed or not only_passed_filters)]
    if not pool or not students:
        return {}

    pairs: List[Tuple[float, int, int, Dict[str, Any]]] = []
    for p_idx, cand in enumerate(pool):
        px = 0.5 * (cand.bbox[0] + cand.bbox[2])
        py = 0.5 * (cand.bbox[1] + cand.bbox[3])

        for tid, sbox, pose in students:
            if not valid_bbox(sbox):
                continue
            exp_box = expand_person_bbox(sbox, cfg.bbox_expand_ratio)
            overlap = box_containment_ratio(cand.bbox, exp_box)
            if overlap < cfg.min_phone_overlap_ratio:
                continue

            cue = evaluate_pose_cues(pose, sbox, cand.bbox, cfg)
            sx1, sy1, sx2, sy2 = (float(sbox[0]), float(sbox[1]), float(sbox[2]), float(sbox[3]))
            diag = max(1.0, float(np.hypot(sx2 - sx1, sy2 - sy1)))
            center_dist = float(np.hypot(px - 0.5 * (sx1 + sx2), py - 0.55 * sy1 - 0.45 * sy2)) / diag

            score = overlap + (0.6 if cue["hand_near_phone"] else 0.0) + cand.conf * 0.2 - center_dist * 0.4
            pairs.append((score, int(tid), p_idx, cue))

    # Greedy descending assignment guarantees unique 1-to-1 pairing.
    pairs.sort(key=lambda item: item[0], reverse=True)
    assigned_students: Dict[int, Tuple[PhoneCandidate, Dict[str, Any]]] = {}
    used_phones = set()

    for _, tid, p_idx, cue in pairs:
        if tid in assigned_students or p_idx in used_phones:
            continue
        assigned_students[tid] = (pool[p_idx], cue)
        used_phones.add(p_idx)

    return assigned_students
