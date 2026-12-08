# MEye-Pro Member 3 — Implementation & Evaluation Report

> **Strict Integrity Note:** No ground-truth labels were fabricated and no unverified candidate frames were counted as accuracy. All quantitative benchmarks below report only what was directly measured on `NVIDIA Quadro RTX 5000 with Max-Q Design` (`bsaigpu`, Python `3.9.18`).

---

## 1. Environment & Pretrained Weights

- **Python / CUDA:** `Python 3.9.18`, `torch 2.5.1+cu118`, `torchvision 0.20.1+cu118`, `ultralytics 8.3.70`, `opencv-python 4.10.0`, `numpy 1.26.4`, `lap 0.5.14`, `cuda True`.
- **Pretrained Weights (`models/`):**
  - `yolo11n.pt` (`5,613,764` bytes)
  - `yolo11m.pt` (`40,684,120` bytes)
  - `yolo11n-pose.pt` (`6,255,593` bytes)
  - Local Torch hub cache (`mobilenet_v3_small-047dcff4.pth`, `10,306,551` bytes) used offline for secondary pen vs. phone crop verification.

---

## 2. Module A — Teacher Board & Movement Tracking

### Bugs Fixed
1. **Track-ID Switch Duration Wipe (`teacher_board_tracker.py`):** Removed automatic `self.reset()` on `person_id` mismatch. Track switches emit `track_id_changed` events and preserve session durations; only explicit `.reset()` clears session state. Added `match_teacher_track()` spatial re-acquisition near `last_bbox` across temporary occlusions.
2. **Position Fallback (`zone_detector.py`):** Fixed `ZoneDetector.get_position(pose, bbox)` ignoring `bbox`. Added fallback order: `shoulder_midpoint` -> `bbox_upper_torso` (`y1 + 0.25 * h`) -> `single_shoulder` -> `hip_midpoint` -> `unknown`.
3. **Deterministic Zone Overlap Priority (`zone_detector.py`):** Replaced `"overlapping_zones"` with configurable `zone_priority` (`podium_area` > `whiteboard_area` > `student_area` > custom > `other`), verified on `test_03_board_podium_IMG_7410_zones.json`.
4. **Missing Optional `student_area` (`zone_detector.py`, `duration_tracker.py`):** Optional missing zones are skipped without crashes or invalid percentage sums (`100%` total preserved).
5. **Package Exports, Config, CLI Calibration (`__init__.py`, `config.py`, `zone_editor.py`):** Added clean exports and `.json.bak` auto-backup in `zone_editor.py`.

### Verified Runs
- **Unit tests (`test_teacher_tracking.py`):** `5 / 5` passed (`0.035s`).
- **GPU Integration Run 1 (`03_board_naseer.mp4`, `03_board_naseer_zones.json`, stride `2`):**
  - Processed `1,141` frames at `10.34 avg_fps` (`device=0`), detecting `12` events (`board_usage_start`/`end` across `1.067s–41.083s+`), `total_duration: 76.03s`, `overlapping_zones: 0.0s`.
  - **Calibration Observation:** `whiteboard_area` in `03_board_naseer_zones.json` was drawn near the bottom floor (`y=0.592..0.983`), below `shoulder_midpoint` (`y~0.3..0.5`), placing torso anchors in `"other"` (`99.91%`) even while board usage fired accurately. Re-calibrating `whiteboard_area` to align with torso height (as in `test_03`) or selecting ankle anchors per camera solves this without code changes.
- **GPU Integration Run 2 (`test_03_board_podium_IMG_7410.mov`, `test_03_board_podium_IMG_7410_zones.json`, stride `3`, `200` frames):**
  - Processed `200` frames at `4.49 avg_fps` (`device=0`), `podium_area: 4.667s (46.73%)`, `other: 5.269s (52.76%)`, `unknown: 0.05s (0.5%)`, `overlapping_zones: 0.0s`, `7` events including `board_usage_start` at `7.929s`.

### Quantitative Benchmark Status
| Metric | Value | Status |
| --- | --- | --- |
| Zone Accuracy / Confusion Matrix / Board PRF1 / Duration MAE | **Not yet evaluated** | `dataset/member_3/teacher_tracking/ground_truth/` currently has `0` verified GT CSV files (`evaluate_teacher_tracking.py` confirmed `"not_yet_evaluated"`). |

---

## 3. Module B — Student Phone Usage Detection

### Implemented Modules (`backend/member_3/phone_detection/`)
- `PhoneDetectionConfig` (`config.py`): Model paths, thresholds, geometry & MobileNet filter settings, temporal windows.
- `PhoneDetector` (`phone_detector.py`): Pretrained `YOLO11m` (`imgsz=1280`, `conf=0.25`) full-frame and person-crop detection + hybrid geometry (`max_aspect_ratio=4.2`, min/max size) and cached `MobileNet_V3_Small` pen rejection (`ballpoint`, `fountain pen`, etc.).
- `phone_association.py`: Unique greedy 1-to-1 student-to-phone matching with `expand_person_bbox` and wrist distance pose cues.
- `TemporalPhoneFilter` (`temporal_filter.py`): Sliding confirmation (`min_confirm_frames=3`, `min_confirm_duration_sec=0.4s` within `window_sec=2.5s`) + `miss_grace_sec=0.8s`.
- `PhoneUsageDetector` (`phone_usage_tracker.py`): Self-contained `.update(person_id, bbox, pose, frame, timestamp)` and `.update_batch(...)` plug-in API with `phone_usage_start`/`end` events.

### Verified Runs
- **Unit tests (`test_phone_detection.py`):** `6 / 6` passed (`0.003s`).
- **GPU Integration Run 1 (`03_front_IMG_7404.mov`, `imgsz=1280`, `conf=0.25`, `filter_mode="hybrid"`, stride `3`, `500` frames):**
  - `avg_fps: 3.32` (`device=0`), `frames_with_confirmed_phone_use: 387`, `filtered_false_positive_candidates: 11`, `event_count: 44`.
- **GPU Integration Run 2 (`04_front_whatsapp.mp4`, `imgsz=1280`, `conf=0.25`, `filter_mode="hybrid"`, stride `3`, `321` frames):**
  - `avg_fps: 5.66` (`device=0`), `frames_with_confirmed_phone_use: 159`, `filtered_false_positive_candidates: 0`, `event_count: 23`.
  - **Empirical Limitation Observed:** On tight tablet-arm student desks (`04_front_whatsapp.mp4`), a stationary flat desk phone lies within ~25–35% of body height from writing wrists (`hand_phone_dist_ratio * 1.25 = 0.525`), so static proximity alone still triggers candidate events at `conf=0.25`. Stationary motion gating and empirically calibrated `phone_conf` from `verified_samples.csv` are needed next.

### Quantitative Benchmark Status (`evaluate_phone_detector.py`)
`dataset/member_3/phone_detection/evaluation/verified/verified_samples.csv` currently contains **`0` verified rows** (`214` unverified candidates: `148` primary BIIT, `66` supplementary Roboflow/SCB). Therefore, **all model comparison metrics remain unmeasured until manual verification**:

| Configuration | Resolution | Precision | Recall | F1 | Pen FP |
| --- | --- | --- | --- | --- | --- |
| `yolo11n_640` | 640 | not yet evaluated | not yet evaluated | not yet evaluated | not yet evaluated |
| `yolo11m_640` | 640 | not yet evaluated | not yet evaluated | not yet evaluated | not yet evaluated |
| `yolo11m_1280` | 1280 | not yet evaluated | not yet evaluated | not yet evaluated | not yet evaluated |
| `yolo11m_person_crop` | 640 crop | not yet evaluated | not yet evaluated | not yet evaluated | not yet evaluated |
| `yolo11m_1280_hybrid_filter` | 1280 | not yet evaluated | not yet evaluated | not yet evaluated | not yet evaluated |

---

## 4. Regression Summary
- `py_compile`: **42 / 42** Python files under `backend/member_3/` passed.
- Preserved experiments: `test_duration.py` and `test_person.py` executed cleanly after all edits.
