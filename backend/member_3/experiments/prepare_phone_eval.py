"""Prepare Member 3 student phone evaluation candidates using pretrained YOLO11 models.

Prioritizes BIIT primary development videos and extracted `phone_frames/`, then
supplements missing angles, gestures, and clean reading/writing negatives from
Roboflow and SCB external datasets. Never accesses `student_videos/test/`, never
modifies original media, and never treats model detections as ground truth.
"""

import argparse
import collections
import csv
import hashlib
import json
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np
import torch
from ultralytics import YOLO

THIS_DIR = Path(__file__).resolve().parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

from eval_common import (  # noqa: E402
    DATASET_ROOT,
    EVAL_ROOT,
    MODELS_ROOT,
    clip_box,
    make_padded_crop,
    read_image_safe,
    repo_rel,
    sync_manifest_views,
    write_image_safe,
)

YOLO_N_PATH = MODELS_ROOT / "yolo11n.pt"
YOLO_M_PATH = MODELS_ROOT / "yolo11m.pt"
YOLO_POSE_PATH = MODELS_ROOT / "yolo11n-pose.pt"

# Target COCO object classes relevant to phones, phone-like distractors, and writing scenes.
COCO_OBJECT_CLASSES = [63, 64, 65, 66, 67, 73]
COCO_CLASS_NAMES = {
    63: "laptop",
    64: "mouse",
    65: "remote",
    66: "keyboard",
    67: "cell phone",
    73: "book",
}
ROBOFLOW_NAMES = ["bullying", "daydreaming", "hand_rising", "human", "phone_use"]


def sha256_file(path: Path) -> str:
    """Compute SHA-256 hash using bounded memory."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def compute_iou(box_a: Sequence[float], box_b: Sequence[float]) -> float:
    """Compute intersection-over-union of two xyxy boxes."""
    ax1, ay1, ax2, ay2 = box_a[:4]
    bx1, by1, bx2, by2 = box_b[:4]
    ix1 = max(ax1, bx1)
    iy1 = max(ay1, by1)
    ix2 = min(ax2, bx2)
    iy2 = min(ay2, by2)
    iw = max(0.0, ix2 - ix1)
    ih = max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0.0:
        return 0.0
    area_a = max(1.0, (ax2 - ax1) * (ay2 - ay1))
    area_b = max(1.0, (bx2 - bx1) * (by2 - by1))
    return inter / (area_a + area_b - inter)


def extract_yolo_detections(result) -> List[Dict]:
    """Convert one Ultralytics Results object to a sorted list of dict detections."""
    boxes = result.boxes
    if boxes is None or len(boxes) == 0:
        return []
    xyxy = boxes.xyxy.cpu().numpy()
    confs = boxes.conf.cpu().numpy()
    clss = boxes.cls.cpu().numpy().astype(int)
    items = []
    for coord, conf, cid in zip(xyxy, confs, clss):
        items.append(
            {
                "box": [float(coord[0]), float(coord[1]), float(coord[2]), float(coord[3])],
                "conf": float(conf),
                "cls_id": int(cid),
                "cls_name": COCO_CLASS_NAMES.get(int(cid), str(int(cid))),
            }
        )
    items.sort(key=lambda d: d["conf"], reverse=True)
    return items


def pair_n_and_m_detections(
    dets_n: List[Dict],
    dets_m: List[Dict],
    iou_thresh: float = 0.35,
) -> List[Dict]:
    """Merge YOLO11n and YOLO11m detections on overlapping objects without dropping either score."""
    used_n = set()
    merged: List[Dict] = []

    for dm in dets_m:
        best_idx = -1
        best_score = 0.0
        for idx, dn in enumerate(dets_n):
            if idx in used_n:
                continue
            iou = compute_iou(dm["box"], dn["box"])
            if iou < iou_thresh:
                continue
            same_cls = dm["cls_id"] == dn["cls_id"]
            score = iou + (0.2 if same_cls else 0.0)
            if score > best_score:
                best_score = score
                best_idx = idx

        if best_idx >= 0:
            dn = dets_n[best_idx]
            used_n.add(best_idx)
            merged.append(
                {
                    "box": dm["box"],
                    "cls_id": dm["cls_id"],
                    "yolo11m_conf": dm["conf"],
                    "yolo11m_class": dm["cls_name"],
                    "yolo11n_conf": dn["conf"],
                    "yolo11n_class": dn["cls_name"],
                }
            )
        else:
            merged.append(
                {
                    "box": dm["box"],
                    "cls_id": dm["cls_id"],
                    "yolo11m_conf": dm["conf"],
                    "yolo11m_class": dm["cls_name"],
                    "yolo11n_conf": 0.0,
                    "yolo11n_class": "none",
                }
            )

    for idx, dn in enumerate(dets_n):
        if idx in used_n:
            continue
        merged.append(
            {
                "box": dn["box"],
                "cls_id": dn["cls_id"],
                "yolo11m_conf": 0.0,
                "yolo11m_class": "none",
                "yolo11n_conf": dn["conf"],
                "yolo11n_class": dn["cls_name"],
            }
        )

    return merged


def map_coco_to_hint(cls_id: int, other_cls_id: Optional[int] = None) -> str:
    """Assign an unverified proposal hint category from COCO detection class."""
    if cls_id == 67:
        return "yolo_cell_phone"
    if cls_id == 65:
        return "yolo_phone_like_remote"
    if cls_id in (63, 64, 66):
        return "yolo_desk_electronics"
    if cls_id == 73:
        return "yolo_notebook_writing"
    if other_cls_id == 67:
        return "yolo_cell_phone"
    return "yolo_other_object"


def extract_pose_candidates(
    pose_result,
    existing_boxes: Sequence[Tuple[int, int, int, int]],
    w: int,
    h: int,
) -> List[Dict]:
    """Propose unannotated hand/face-touch and desk/lap hand ROIs from YOLO11n-pose."""
    boxes = pose_result.boxes
    kpts = pose_result.keypoints
    if boxes is None or kpts is None or len(boxes) == 0:
        return []

    xyxy_arr = boxes.xyxy.cpu().numpy()
    kxy_arr = kpts.xy.cpu().numpy()
    kconf_arr = kpts.conf.cpu().numpy() if kpts.conf is not None else np.ones(kxy_arr.shape[:2])

    candidates: List[Dict] = []
    for p_box, pts, confs in zip(xyxy_arr, kxy_arr, kconf_arr):
        pw = float(p_box[2] - p_box[0])
        ph = float(p_box[3] - p_box[1])
        if pw < 45 or ph < 65:
            continue

        # Estimate upper-body reference scale cleanly from shoulders (5, 6) or box width.
        sh_dist = pw * 0.45
        if confs[5] > 0.35 and confs[6] > 0.35:
            sh_dist = max(20.0, float(np.linalg.norm(pts[5] - pts[6])))

        head_pts = [pts[i] for i in (0, 1, 2, 3, 4) if confs[i] > 0.35]
        wrists = [(idx, pts[idx]) for idx in (9, 10) if confs[idx] > 0.35]
        if not wrists:
            continue

        face_hit = False
        if head_pts:
            head_center = np.mean(head_pts, axis=0)
            for _, wpt in wrists:
                dist = float(np.linalg.norm(wpt - head_center))
                if dist <= 1.25 * sh_dist:
                    pad_r = max(42.0, 0.9 * sh_dist)
                    cx = 0.5 * (wpt[0] + head_center[0])
                    cy = 0.5 * (wpt[1] + head_center[1])
                    roi = clip_box(cx - pad_r, cy - pad_r, cx + pad_r, cy + pad_r, w, h)
                    if not any(compute_iou(roi, eb) > 0.35 for eb in existing_boxes):
                        candidates.append(
                            {
                                "box": roi,
                                "hint": "pose_hand_near_face",
                                "note": "Pose wrist near nose/ear/chin without YOLO object box; review for call vs face/hair touch.",
                            }
                        )
                    face_hit = True
                    break

        if face_hit:
            continue

        # Otherwise check wrist position near desk/lap level (useful for missed phones, pens, notebooks).
        wrist_pts = [wpt for _, wpt in wrists]
        shoulder_ys = [pts[i][1] for i in (5, 6) if confs[i] > 0.35]
        if shoulder_ys and min(wpt[1] for wpt in wrist_pts) > np.mean(shoulder_ys) + 0.15 * sh_dist:
            xs = [wpt[0] for wpt in wrist_pts]
            ys = [wpt[1] for wpt in wrist_pts]
            pad_x = max(48.0, 0.85 * sh_dist)
            pad_y = max(44.0, 0.75 * sh_dist)
            roi = clip_box(min(xs) - pad_x, min(ys) - pad_y, max(xs) + pad_x, max(ys) + pad_y, w, h)
            # Only trigger missed-hand ROI when no YOLO cell phone box already covers those wrists.
            covered = any(compute_iou(roi, eb) > 0.30 for eb in existing_boxes)
            if not covered:
                candidates.append(
                    {
                        "box": roi,
                        "hint": "pose_wrist_desk_or_lap",
                        "note": "Pose wrist desk/lap ROI not overlapped by YOLO phone/object box; check for pen writing or missed phone.",
                    }
                )

    return candidates


def parse_phone_frames_csv() -> Dict[Path, Tuple[str, float]]:
    """Map resolved path of each extracted frame in `phone_frames/` to (source_video, timestamp)."""
    csv_path = DATASET_ROOT / "phone_frames" / "phone_frames_index.csv"
    mapping: Dict[Path, Tuple[str, float]] = {}
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            frame_abs = (DATASET_ROOT / row["frame_file"]).resolve()
            mapping[frame_abs] = (row["source_video"], float(row["timestamp_sec"]))
    return mapping


def collect_primary_frame_entries() -> List[Dict]:
    """Collect ordered primary dev frames from `phone_frames/` + non-overlapping `student_videos/train/` timestamps."""
    entries: List[Dict] = []
    pf_map = parse_phone_frames_csv()
    pf_by_video: Dict[str, List[Tuple[float, Path]]] = collections.defaultdict(list)
    for frame_path, (src_vid, ts) in sorted(pf_map.items()):
        pf_by_video[src_vid].append((ts, frame_path))
        entries.append(
            {
                "priority_tier": "primary",
                "original_source": "university_phone_frames",
                "source_group": f"biit_{Path(src_vid).stem}",
                "source_video_or_sequence": Path(src_vid).name,
                "source_path": f"dataset/{src_vid}",
                "image_path": frame_path,
                "video_path": None,
                "timestamp_sec": ts,
            }
        )

    # Sample intermediate timestamps from university dev videos (strictly train/ only, NEVER test/).
    train_dir = DATASET_ROOT / "student_videos" / "train"
    for vid_path in sorted(train_dir.iterdir()):
        if not vid_path.is_file():
            continue
        vid_rel = f"student_videos/train/{vid_path.name}"
        existing_ts = [t for t, _ in pf_by_video.get(vid_rel, [])]
        cap = cv2.VideoCapture(str(vid_path), cv2.CAP_FFMPEG)
        if not cap.isOpened():
            continue
        try:
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
            frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            dur = frame_count / fps if fps > 0 else 0.0
        finally:
            cap.release()

        # Sample at 2.0s intervals away from existing 4s ticks, plus focused 1s steps around 04_front_whatsapp 17..25s.
        target_times = [2.0 + 4.0 * k for k in range(int(dur // 4) + 1) if 2.0 + 4.0 * k < dur - 0.5]
        if "04_front_whatsapp" in vid_path.name:
            target_times.extend([17.0, 18.0, 19.0, 21.0, 22.0, 23.0])
        elif "03_front_IMG_7404" in vid_path.name:
            target_times.extend([18.0, 22.0, 26.0, 34.0, 38.0, 42.0, 46.0])

        unique_times = sorted(set(round(t, 3) for t in target_times if t < dur - 0.3))
        for ts in unique_times:
            if any(abs(ts - et) < 0.8 for et in existing_ts):
                continue
            entries.append(
                {
                    "priority_tier": "primary",
                    "original_source": "university_student_videos",
                    "source_group": f"biit_{vid_path.stem}",
                    "source_video_or_sequence": vid_path.name,
                    "source_path": repo_rel(vid_path),
                    "image_path": None,
                    "video_path": vid_path,
                    "timestamp_sec": ts,
                }
            )

    entries.sort(key=lambda e: (e["source_group"], e["timestamp_sec"], 0 if e["original_source"] == "university_phone_frames" else 1))
    return entries


def read_entry_image(entry: Dict) -> Optional[np.ndarray]:
    """Load an image file or seek & read an EXIF-oriented frame from a development video."""
    if entry["image_path"] is not None:
        return read_image_safe(entry["image_path"])

    vid_path = entry["video_path"]
    cap = cv2.VideoCapture(str(vid_path), cv2.CAP_FFMPEG)
    if not cap.isOpened():
        return None
    try:
        cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 1)
        cap.set(cv2.CAP_PROP_POS_MSEC, float(entry["timestamp_sec"]) * 1000.0)
        ok, frame = cap.read()
        return frame if ok else None
    finally:
        cap.release()


def roboflow_seq_and_frame(name: str) -> Tuple[str, int]:
    """Parse Roboflow filename into (sequence_group, numeric_frame_index)."""
    match = re.match(r"^(sample_\d+)_(\d+)_jpg\.rf\.", name)
    if match:
        return f"rf_{match.group(1)}", int(match.group(2))
    return "rf_istockphoto", 0


def collect_roboflow_entries(max_images: int = 24) -> List[Dict]:
    """Select widely spaced Roboflow images preserving sequence grouping to avoid adjacent duplicates."""
    rf_root = DATASET_ROOT / "new _ prepared_data_set"
    grouped: Dict[str, List[Tuple[int, Path, Path, str]]] = collections.defaultdict(list)
    for split in ("train", "valid"):
        idir = rf_root / split / "images"
        ldir = rf_root / split / "labels"
        for img_p in sorted(idir.glob("*.jpg")):
            lbl_p = ldir / f"{img_p.stem}.txt"
            if not lbl_p.is_file():
                continue
            seq_grp, frame_idx = roboflow_seq_and_frame(img_p.name)
            grouped[seq_grp].append((frame_idx, img_p, lbl_p, split))

    selected: List[Dict] = []
    # Include the stock classroom photo plus evenly spaced samples across sample_1, sample_2, sample_3.
    per_seq_quota = {"rf_istockphoto": 1, "rf_sample_1": 8, "rf_sample_2": 8, "rf_sample_3": 7}
    for seq_grp, items in sorted(grouped.items()):
        items.sort(key=lambda x: (x[0], x[1].name))
        # Prefer frames containing phone_use, hand_rising, or daydreaming for complementary behaviors.
        enriched = []
        for idx, img_p, lbl_p, split in items:
            cids = {int(ln.split()[0]) for ln in lbl_p.read_text(encoding="utf-8").splitlines() if ln.strip()}
            enriched.append((idx, img_p, lbl_p, split, cids))

        quota = min(per_seq_quota.get(seq_grp, max_images // 4), len(enriched))
        if quota <= 0:
            continue
        stride = max(1, len(enriched) // quota)
        picked = enriched[::stride][:quota]
        for frame_idx, img_p, lbl_p, split, _ in picked:
            selected.append(
                {
                    "priority_tier": "supplementary",
                    "original_source": "roboflow_student_phone",
                    "source_group": seq_grp,
                    "source_video_or_sequence": f"{seq_grp.replace('rf_', '')}:{split}:{frame_idx}",
                    "source_path": repo_rel(img_p),
                    "image_path": img_p,
                    "label_path": lbl_p,
                    "timestamp_sec": "",
                }
            )
    return selected[:max_images]


def collect_scb_reading_writing_entries(max_images: int = 16) -> List[Dict]:
    """Select unique SCB reading/writing frames across distinct classrooms, excluding patrol overlaps."""
    np_root = DATASET_ROOT / "new _ prepared_data_set"
    exclude_hashes = set()
    for folder in ("巡视", "教师板书"):
        for p in (np_root / folder).glob("*.jpg"):
            exclude_hashes.add(sha256_file(p))

    rw_by_prefix: Dict[str, List[Path]] = collections.defaultdict(list)
    for img_p in sorted((np_root / "读写").glob("*.jpg")):
        if sha256_file(img_p) in exclude_hashes:
            continue
        prefix = img_p.name.split("_")[0] if "_" in img_p.name else img_p.stem[:4]
        rw_by_prefix[f"scb_{prefix}"].append(img_p)

    # Pick one clean frame from evenly spaced classroom/session prefixes.
    prefixes = sorted(rw_by_prefix.keys())
    stride = max(1, len(prefixes) // max_images)
    selected_prefixes = prefixes[::stride][:max_images]
    entries: List[Dict] = []
    for grp in selected_prefixes:
        imgs = rw_by_prefix[grp]
        img_p = imgs[len(imgs) // 2]
        entries.append(
            {
                "priority_tier": "supplementary",
                "original_source": "scb_reading_writing",
                "source_group": grp,
                "source_video_or_sequence": img_p.stem,
                "source_path": repo_rel(img_p),
                "image_path": img_p,
                "timestamp_sec": "",
            }
        )
    return entries


class CandidateTracker:
    """Suppress excessive near-identical consecutive object crops within a sequence."""

    def __init__(self, obj_gap_sec: float = 8.0, pose_gap_sec: float = 10.0) -> None:
        self.obj_gap_sec = obj_gap_sec
        self.pose_gap_sec = pose_gap_sec
        self.last_seen: Dict[Tuple[str, str, int, int], float] = {}
        self.seq_caps: Dict[Tuple[str, str], int] = collections.Counter()

    def allow(
        self,
        source_group: str,
        hint: str,
        box: Tuple[int, int, int, int],
        w: int,
        h: int,
        timestamp_sec: float,
        max_per_seq_hint: int,
        min_gap_override: Optional[float] = None,
    ) -> bool:
        if self.seq_caps[(source_group, hint)] >= max_per_seq_hint:
            return False
        cx = int(((box[0] + box[2]) / 2.0) / max(1, w) * 6)
        cy = int(((box[1] + box[3]) / 2.0) / max(1, h) * 6)
        key = (source_group, hint, cx, cy)
        default_gap = self.pose_gap_sec if hint.startswith("pose_") else self.obj_gap_sec
        gap = min_gap_override if min_gap_override is not None else default_gap
        prev_t = self.last_seen.get(key)
        if prev_t is not None and abs(timestamp_sec - prev_t) < gap:
            return False
        self.last_seen[key] = timestamp_sec
        self.seq_caps[(source_group, hint)] += 1
        return True


def build_candidate_row(
    sample_id: str,
    entry: Dict,
    frame_out: Path,
    crop_out: Path,
    w: int,
    h: int,
    box: Tuple[int, int, int, int],
    hint: str,
    y11n_conf: float,
    y11m_conf: float,
    y11n_cls: str,
    y11m_cls: str,
    notes: str,
) -> Dict[str, str]:
    """Format one unverified candidate manifest record."""
    x1, y1, x2, y2 = box
    ts_str = f"{entry['timestamp_sec']:.3f}" if isinstance(entry["timestamp_sec"], float) else ""
    return {
        "sample_id": sample_id,
        "priority_tier": entry["priority_tier"],
        "original_source": entry["original_source"],
        "source_group": entry["source_group"],
        "source_video_or_sequence": entry["source_video_or_sequence"],
        "source_path": entry["source_path"],
        "frame_path": repo_rel(frame_out),
        "crop_path": repo_rel(crop_out),
        "timestamp_sec": ts_str,
        "frame_w": str(w),
        "frame_h": str(h),
        "bbox_x1": str(x1),
        "bbox_y1": str(y1),
        "bbox_x2": str(x2),
        "bbox_y2": str(y2),
        "bbox_xyxy": f"{x1},{y1},{x2},{y2}",
        "candidate_hint": hint,
        "object_label": "unlabeled",
        "activity_label": "unlabeled",
        "yolo11n_conf": f"{y11n_conf:.4f}",
        "yolo11m_conf": f"{y11m_conf:.4f}",
        "yolo11n_class": y11n_cls,
        "yolo11m_class": y11m_cls,
        "manual_box": "false",
        "verification_status": "unverified",
        "reviewed_at": "",
        "notes": notes,
    }


def save_manifest_views(rows: List[Dict[str, str]], summary: Dict) -> None:
    """Write evaluation README alongside synced manifest CSVs and JSON summary."""
    sync_manifest_views(rows, eval_root=EVAL_ROOT, summary=summary)
    readme = """# Member 3 — Phone Detection Evaluation Dataset

All candidate bounding boxes are harvested using existing pretrained `yolo11n.pt`, `yolo11m.pt`, and `yolo11n-pose.pt` weights (plus Roboflow person-behavior context cues where physical phone detectors missed).

- **Unverified vs. Verified:** Model proposals are **never** ground truth. Every initial row has `verification_status=unverified` and `object_label=unlabeled`.
- **Leakage Control:** Evaluate and split strictly by `source_group` so adjacent frames from the same video or Roboflow sequence (`sample_1/2/3`) stay in the same fold.
- **Held-Out Test Isolation:** `dataset/student_videos/test/` was never accessed during candidate harvesting.
"""
    (EVAL_ROOT / "README.md").write_text(readme, encoding="utf-8")


def harvest_primary(
    model_n: YOLO,
    model_m: YOLO,
    model_pose: YOLO,
    device: str,
    conf: float,
    counters: Dict[str, int],
) -> Tuple[List[Dict[str, str]], set]:
    """Harvest diverse candidates from BIIT university dev videos & `phone_frames/`."""
    entries = collect_primary_frame_entries()
    tracker = CandidateTracker(obj_gap_sec=8.0, pose_gap_sec=12.0)
    rows: List[Dict[str, str]] = []
    frames_used = set()

    # Per-hint caps inside each university clip to avoid domination by stationary desks/laptops.
    hint_caps = {
        "yolo_cell_phone": 14,
        "yolo_phone_like_remote": 8,
        "yolo_desk_electronics": 4,
        "yolo_notebook_writing": 6,
        "pose_hand_near_face": 6,
        "pose_wrist_desk_or_lap": 10,
    }

    for entry in entries:
        frame = read_entry_image(entry)
        if frame is None:
            continue
        h, w = frame.shape[:2]

        rn = model_n.predict(frame, classes=COCO_OBJECT_CLASSES, conf=conf, device=device, verbose=False)[0]
        rm = model_m.predict(frame, classes=COCO_OBJECT_CLASSES, conf=conf, device=device, verbose=False)[0]
        rp = model_pose.predict(frame, conf=0.25, device=device, verbose=False)[0]

        merged = pair_n_and_m_detections(extract_yolo_detections(rn), extract_yolo_detections(rm))
        # Prioritize phone & remote first, then notebooks/electronics.
        merged.sort(key=lambda d: (0 if d["cls_id"] in (67, 65) else 1, -max(d["yolo11n_conf"], d["yolo11m_conf"])))

        kept_for_frame: List[Dict] = []
        phone_boxes: List[Tuple[int, int, int, int]] = []
        all_obj_boxes: List[Tuple[int, int, int, int]] = []

        for det in merged:
            box = clip_box(*det["box"], w=w, h=h)
            hint = map_coco_to_hint(det["cls_id"])
            if det["cls_id"] == 67:
                phone_boxes.append(box)
            all_obj_boxes.append(box)

            if not tracker.allow(
                entry["source_group"],
                hint,
                box,
                w,
                h,
                float(entry["timestamp_sec"]),
                hint_caps.get(hint, 6),
            ):
                continue

            note = (
                f"Pretrained candidate ({det['yolo11n_class']}={det['yolo11n_conf']:.2f}, "
                f"{det['yolo11m_class']}={det['yolo11m_conf']:.2f}); requires manual review."
            )
            kept_for_frame.append(
                {
                    "box": box,
                    "hint": hint,
                    "y11n_conf": det["yolo11n_conf"],
                    "y11m_conf": det["yolo11m_conf"],
                    "y11n_cls": det["yolo11n_class"],
                    "y11m_cls": det["yolo11m_class"],
                    "note": note,
                }
            )

        # Ensure missed-phone events around 04_front_whatsapp t~20s & clip poses also yield ROIs.
        ts_val = float(entry["timestamp_sec"])
        is_whatsapp_window = "04_front_whatsapp" in entry["source_group"] and 19.5 <= ts_val <= 23.5
        pose_cands = extract_pose_candidates(rp, phone_boxes, w, h)
        for pc in pose_cands:
            hint = pc["hint"]
            box = pc["box"]
            # Allow capturing clip_04_t20.000s.jpg where YOLO missed the handheld phone.
            gap_override = 0.8 if (is_whatsapp_window and 19.8 <= ts_val <= 20.5) else (4.0 if is_whatsapp_window else None)
            cap = hint_caps.get(hint, 8) + (8 if is_whatsapp_window else 0)
            if not tracker.allow(
                entry["source_group"],
                hint,
                box,
                w,
                h,
                float(entry["timestamp_sec"]),
                cap,
                min_gap_override=gap_override,
            ):
                continue
            # Check if an object box overlaps strongly so YOLO confidences are preserved accurately.
            y11n_c, y11m_c, y11n_n, y11m_n = 0.0, 0.0, "none", "none"
            for det in merged:
                dbox = clip_box(*det["box"], w=w, h=h)
                if compute_iou(box, dbox) > 0.30:
                    y11n_c = max(y11n_c, det["yolo11n_conf"])
                    y11m_c = max(y11m_c, det["yolo11m_conf"])
                    y11n_n = det["yolo11n_class"] if det["yolo11n_conf"] > 0 else y11n_n
                    y11m_n = det["yolo11m_class"] if det["yolo11m_conf"] > 0 else y11m_n
            kept_for_frame.append(
                {
                    "box": box,
                    "hint": hint,
                    "y11n_conf": y11n_c,
                    "y11m_conf": y11m_c,
                    "y11n_cls": y11n_n,
                    "y11m_cls": y11m_n,
                    "note": pc["note"],
                }
            )

        if not kept_for_frame:
            continue

        ts_tag = f"{int(round(float(entry['timestamp_sec']) * 1000)):06d}ms"
        frame_name = f"{entry['source_group']}_{ts_tag}.jpg"
        frame_out = EVAL_ROOT / "primary" / "frames" / frame_name
        if not frame_out.exists():
            write_image_safe(frame_out, frame)
        frames_used.add(frame_name)

        for cand in kept_for_frame:
            counters["primary"] += 1
            sid = f"EV_PRI_{counters['primary']:04d}"
            crop_out = EVAL_ROOT / "primary" / "crops" / f"{sid}.jpg"
            write_image_safe(crop_out, make_padded_crop(frame, cand["box"]))
            rows.append(
                build_candidate_row(
                    sid,
                    entry,
                    frame_out,
                    crop_out,
                    w,
                    h,
                    cand["box"],
                    cand["hint"],
                    cand["y11n_conf"],
                    cand["y11m_conf"],
                    cand["y11n_cls"],
                    cand["y11m_cls"],
                    cand["note"],
                )
            )

    return rows, frames_used


def harvest_supplementary(
    model_n: YOLO,
    model_m: YOLO,
    model_pose: YOLO,
    device: str,
    conf: float,
    counters: Dict[str, int],
) -> Tuple[List[Dict[str, str]], set]:
    """Harvest supplementary candidates from Roboflow and SCB `读写` without fabricating labels."""
    rows: List[Dict[str, str]] = []
    frames_used = set()

    # 1. Roboflow supplementary (diverse cross-room angles, hand_rising/daydreaming, and YOLO misses).
    rf_entries = collect_roboflow_entries(max_images=24)
    rf_group_caps = collections.Counter()
    for entry in rf_entries:
        frame = read_entry_image(entry)
        if frame is None:
            continue
        h, w = frame.shape[:2]
        rn = model_n.predict(frame, classes=COCO_OBJECT_CLASSES, conf=conf, device=device, verbose=False)[0]
        rm = model_m.predict(frame, classes=COCO_OBJECT_CLASSES, conf=conf, device=device, verbose=False)[0]
        merged = pair_n_and_m_detections(extract_yolo_detections(rn), extract_yolo_detections(rm))

        kept: List[Dict] = []
        phone_hits: List[Tuple[int, int, int, int]] = []
        for det in merged:
            if det["cls_id"] not in (67, 65, 63, 73):
                continue
            box = clip_box(*det["box"], w=w, h=h)
            hint = map_coco_to_hint(det["cls_id"])
            if det["cls_id"] == 67:
                phone_hits.append(box)
            if rf_group_caps[(entry["source_group"], hint)] >= (4 if det["cls_id"] == 67 else 2):
                continue
            rf_group_caps[(entry["source_group"], hint)] += 1
            kept.append(
                {
                    "box": box,
                    "hint": hint,
                    "y11n_conf": det["yolo11n_conf"],
                    "y11m_conf": det["yolo11m_conf"],
                    "y11n_cls": det["yolo11n_class"],
                    "y11m_cls": det["yolo11m_class"],
                    "note": "Supplementary Roboflow physical object detection; unverified.",
                }
            )

        # Read Roboflow person-behavior `.txt` labels cleanly to harvest missed physical phones & posture distractors.
        lbl_lines = entry["label_path"].read_text(encoding="utf-8").splitlines()
        for ln in lbl_lines:
            parts = ln.split()
            if len(parts) < 5:
                continue
            cid = int(parts[0])
            cname = ROBOFLOW_NAMES[cid]
            cx, cy, bw, bh = map(float, parts[1:5])
            sbox = clip_box((cx - bw / 2) * w, (cy - bh / 2) * h, (cx + bw / 2) * w, (cy + bh / 2) * h, w, h)
            if cname == "phone_use":
                # Check if YOLO detected a phone inside this student region; if NOT, emit missed-phone review box!
                inside = any(
                    max(sbox[0], pb[0]) < min(sbox[2], pb[2]) and max(sbox[1], pb[1]) < min(sbox[3], pb[3])
                    for pb in phone_hits
                )
                if not inside and rf_group_caps[(entry["source_group"], "rf_phone_use_missed_phone")] < 5:
                    rf_group_caps[(entry["source_group"], "rf_phone_use_missed_phone")] += 1
                    kept.append(
                        {
                            "box": sbox,
                            "hint": "rf_phone_use_missed_phone",
                            "y11n_conf": 0.0,
                            "y11m_conf": 0.0,
                            "y11n_cls": "none",
                            "y11m_cls": "none",
                            "note": "Roboflow `phone_use` student region where YOLO11n/11m missed physical phone; inspect or draw tight box.",
                        }
                    )
            elif cname in ("hand_rising", "daydreaming") and rf_group_caps[(entry["source_group"], "rf_posture_distractor")] < 3:
                rf_group_caps[(entry["source_group"], "rf_posture_distractor")] += 1
                kept.append(
                    {
                        "box": sbox,
                        "hint": "rf_posture_distractor",
                        "y11n_conf": 0.0,
                        "y11m_conf": 0.0,
                        "y11n_cls": "none",
                        "y11m_cls": "none",
                        "note": f"Roboflow `{cname}` student posture distractor; unverified negative control.",
                    }
                )

        if not kept:
            continue
        frame_name = f"{entry['source_group']}_{entry['image_path'].stem[:32]}.jpg"
        frame_out = EVAL_ROOT / "supplementary" / "frames" / frame_name
        if not frame_out.exists():
            write_image_safe(frame_out, frame)
        frames_used.add(frame_name)

        for cand in kept:
            counters["supplementary"] += 1
            sid = f"EV_SUP_{counters['supplementary']:04d}"
            crop_out = EVAL_ROOT / "supplementary" / "crops" / f"{sid}.jpg"
            write_image_safe(crop_out, make_padded_crop(frame, cand["box"]))
            rows.append(
                build_candidate_row(
                    sid,
                    entry,
                    frame_out,
                    crop_out,
                    w,
                    h,
                    cand["box"],
                    cand["hint"],
                    cand["y11n_conf"],
                    cand["y11m_conf"],
                    cand["y11n_cls"],
                    cand["y11m_cls"],
                    cand["note"],
                )
            )

    # 2. SCB `读写` supplementary (clean reading/writing scenes + writing-hand ROIs).
    scb_entries = collect_scb_reading_writing_entries(max_images=16)
    for entry in scb_entries:
        frame = read_entry_image(entry)
        if frame is None:
            continue
        h, w = frame.shape[:2]
        rn = model_n.predict(frame, classes=COCO_OBJECT_CLASSES, conf=conf, device=device, verbose=False)[0]
        rm = model_m.predict(frame, classes=COCO_OBJECT_CLASSES, conf=conf, device=device, verbose=False)[0]
        rp = model_pose.predict(frame, conf=0.25, device=device, verbose=False)[0]
        merged = pair_n_and_m_detections(extract_yolo_detections(rn), extract_yolo_detections(rm))

        kept: List[Dict] = []
        # Keep any false-positive cell phone/remote detections or 1 representative book/writing pose ROI per SCB scene.
        for det in merged:
            if det["cls_id"] in (67, 65):
                kept.append(
                    {
                        "box": clip_box(*det["box"], w=w, h=h),
                        "hint": map_coco_to_hint(det["cls_id"]),
                        "y11n_conf": det["yolo11n_conf"],
                        "y11m_conf": det["yolo11m_conf"],
                        "y11n_cls": det["yolo11n_class"],
                        "y11m_cls": det["yolo11m_class"],
                        "note": "SCB reading/writing false-positive/phone-like candidate; verify carefully.",
                    }
                )
        pose_cands = extract_pose_candidates(rp, [], w, h)
        desk_rois = [pc for pc in pose_cands if pc["hint"] == "pose_wrist_desk_or_lap"][:2]
        for pc in desk_rois:
            kept.append(
                {
                    "box": pc["box"],
                    "hint": "scb_writing_desk_roi",
                    "y11n_conf": 0.0,
                    "y11m_conf": 0.0,
                    "y11n_cls": "none",
                    "y11m_cls": "none",
                    "note": "SCB reading/writing pose hand-desk ROI (unverified negative candidate; check for pen/notebook).",
                }
            )
        if not kept and merged:
            det = merged[0]
            kept.append(
                {
                    "box": clip_box(*det["box"], w=w, h=h),
                    "hint": map_coco_to_hint(det["cls_id"]),
                    "y11n_conf": det["yolo11n_conf"],
                    "y11m_conf": det["yolo11m_conf"],
                    "y11n_cls": det["yolo11n_class"],
                    "y11m_cls": det["yolo11m_class"],
                    "note": "SCB reading/writing desk object candidate; unverified.",
                }
            )
        if not kept:
            continue

        frame_name = f"scb_rw_{entry['image_path'].name}"
        frame_out = EVAL_ROOT / "supplementary" / "frames" / frame_name
        if not frame_out.exists():
            write_image_safe(frame_out, frame)
        frames_used.add(frame_name)

        for cand in kept:
            counters["supplementary"] += 1
            sid = f"EV_SUP_{counters['supplementary']:04d}"
            crop_out = EVAL_ROOT / "supplementary" / "crops" / f"{sid}.jpg"
            write_image_safe(crop_out, make_padded_crop(frame, cand["box"]))
            rows.append(
                build_candidate_row(
                    sid,
                    entry,
                    frame_out,
                    crop_out,
                    w,
                    h,
                    cand["box"],
                    cand["hint"],
                    cand["y11n_conf"],
                    cand["y11m_conf"],
                    cand["y11n_cls"],
                    cand["y11m_cls"],
                    cand["note"],
                )
            )

    return rows, frames_used


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Harvest unverified evaluation candidate samples using existing YOLO11n/11m/pose weights."
    )
    parser.add_argument("--conf", type=float, default=0.12, help="Low candidate detection confidence threshold.")
    parser.add_argument("--device", default="auto", help="Device ('auto', '0', 'cpu').")
    parser.add_argument("--clean", action="store_true", help="Remove existing unverified evaluation frames/crops first.")
    args = parser.parse_args()

    for wp in (YOLO_N_PATH, YOLO_M_PATH, YOLO_POSE_PATH):
        if not wp.is_file():
            raise FileNotFoundError(f"Expected local pretrained weight missing: {wp}")

    if args.clean and EVAL_ROOT.exists():
        shutil.rmtree(EVAL_ROOT)

    device = ("0" if torch.cuda.is_available() else "cpu") if args.device == "auto" else args.device
    model_n = YOLO(str(YOLO_N_PATH))
    model_m = YOLO(str(YOLO_M_PATH))
    model_pose = YOLO(str(YOLO_POSE_PATH))

    counters = {"primary": 0, "supplementary": 0}
    pri_rows, pri_frames = harvest_primary(model_n, model_m, model_pose, device, args.conf, counters)
    sup_rows, sup_frames = harvest_supplementary(model_n, model_m, model_pose, device, args.conf, counters)
    all_rows = pri_rows + sup_rows

    summary = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "models_used": ["yolo11n.pt", "yolo11m.pt", "yolo11n-pose.pt"],
        "conf_threshold": args.conf,
        "held_out_test_touched": False,
        "total_candidates": len(all_rows),
        "primary_candidates": len(pri_rows),
        "supplementary_candidates": len(sup_rows),
        "primary_frames": len(pri_frames),
        "supplementary_frames": len(sup_frames),
        "verified_samples": 0,
        "by_original_source": dict(collections.Counter(r["original_source"] for r in all_rows)),
        "by_candidate_hint": dict(collections.Counter(r["candidate_hint"] for r in all_rows)),
        "by_source_group": dict(collections.Counter(r["source_group"] for r in all_rows)),
    }
    save_manifest_views(all_rows, summary)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
