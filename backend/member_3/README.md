# MEye-Pro — Member 3 Standalone Computer Vision Modules

Independent, pretrained-only plug-in modules developed in Python 3.9 (`bsaigpu` Conda environment, CUDA 11.8):

1. **Module A — Teacher Board & Movement Tracking (`backend/member_3/teacher_tracking/`)**
2. **Module B — Student Phone Usage Detection (`backend/member_3/phone_detection/`)**

---

## Quick Environment Setup

All scripts use the existing `bsaigpu` environment (do not create new environments or upgrade packages):

```powershell
cd C:\Users\Muneeb\Projects\mi_eye-pro
$PY = "C:\Users\Muneeb\miniconda3\envs\bsaigpu\python.exe"
```

Pretrained weights expected under `models/`:
- `yolo11n.pt` (lightweight detection baseline)
- `yolo11m.pt` (primary phone detection model)
- `yolo11n-pose.pt` (17-keypoint human pose estimation + BoT-SORT tracking)

---

## Module A — Teacher Board & Movement Tracking

### Public API

```python
from backend.member_3.teacher_tracking import TeacherBoardTracker, TeacherTrackingConfig

cfg = TeacherTrackingConfig(
    zone_priority=("podium_area", "whiteboard_area", "student_area"),
    board_confirmation_time=1.0,
    loss_grace_sec=2.5,
)
tracker = TeacherBoardTracker("dataset/member_3/teacher_tracking/calibration/test_03_board_podium_IMG_7410_zones.json", config=cfg)

result = tracker.update(
    person_id=teacher_id,
    bbox=bbox,        # [x1, y1, x2, y2] or None if temporarily lost
    pose=pose,        # (17, 3) COCO keypoints or None
    frame=frame,      # BGR ndarray
    timestamp=ts_sec, # float seconds
)
```

- **Position Estimation & Fallback:** `shoulder_midpoint` -> `bbox_upper_torso` (`y1 + 0.25 * height`) -> `single_shoulder` -> `hip_midpoint` -> `unknown`.
- **Overlap Resolution:** Deterministic zone priority (`podium_area` > `whiteboard_area` > `student_area` > `other`) instead of returning ambiguous overlap labels. Missing optional zones (such as absent `student_area`) are handled safely.
- **Track Continuity:** Temporary detection drops or BoT-SORT track ID switches emit `track_id_changed` / `teacher_lost` events **without** erasing accumulated session durations. Only `.reset()` clears session history.

### Calibration & Standalone Demo

```powershell
# Interactive zone calibration (creates .json.bak backup before overwriting)
& $PY backend\member_3\teacher_tracking\zone_editor.py --video dataset\teacher_videos\train\03_board_naseer.mp4

# Interactive GUI demo (click teacher to start tracking, R to reselect, Q to quit)
& $PY backend\member_3\demos\teacher_demo.py

# Headless GPU demo saving MP4 + JSON session summary
& $PY backend\member_3\demos\teacher_demo.py --headless --auto-select
```

---

## Module B — Student Phone Usage Detection

### Public API

```python
from backend.member_3.phone_detection import PhoneDetectionConfig, PhoneUsageDetector

cfg = PhoneDetectionConfig(imgsz=1280, phone_conf=0.25, filter_mode="hybrid", min_confirm_frames=3)
detector = PhoneUsageDetector(config=cfg)

# Single-student plug-in call
res = detector.update(person_id=student_id, bbox=person_bbox, pose=pose, frame=frame, timestamp=ts_sec)

# Multi-student shared-inference batch call (1-to-1 phone-to-student association)
outputs, raw_candidates = detector.update_batch(students, frame, timestamp=ts_sec)
```

- **Secondary False-Positive Filter (`filter_mode="hybrid"`):** Combines box geometry checks (rejects extreme pen-like aspect ratios and oversized boxes) with locally cached pretrained ImageNet `MobileNet_V3_Small` crop screening (rejects high-confidence `"ballpoint"`, `"fountain pen"`, etc.).
- **1-to-1 Association & Unused Desk Check:** Each phone is assigned greedily to at most one student (`expand_person_bbox` + wrist distance); phones sitting far from confident student wrists are flagged `"uncertain"` (`unused_desk_suspected`).
- **Temporal Confirmation:** Requires sustained presence (`min_confirm_frames=3`, `min_confirm_duration_sec=0.4s` within `window_sec=2.5s`) while tolerating brief detector drops up to `miss_grace_sec=0.8s`.

### Manual Annotation, Benchmark & Demo Commands

```powershell
# 1. Manually verify harvested BIIT evaluation candidates (P=Phone, N=Pen, O=Other, U=Uncertain)
& $PY backend\member_3\experiments\annotate_phone_eval.py --tier primary

# 2. Benchmark YOLO11n/11m/crop/hybrid-filter against verified ground truth
& $PY backend\member_3\phone_detection\evaluation\evaluate_phone_detector.py

# 3. Standalone phone demo (interactive or --headless GPU pass)
& $PY backend\member_3\demos\phone_demo.py --headless
```

---

## Running Tests

```powershell
& $PY backend\member_3\teacher_tracking\tests\test_teacher_tracking.py
& $PY backend\member_3\phone_detection\tests\test_phone_detection.py
```
