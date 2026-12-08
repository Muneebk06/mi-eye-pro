"""Configuration dataclass for Member 3 Student Phone Usage Detection."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Tuple

REPO_ROOT = Path(__file__).resolve().parents[3]


@dataclass
class PhoneDetectionConfig:
    """Configurable parameters for phone detection, association, filtering, and temporal smoothing."""

    yolo_model_path: Path = REPO_ROOT / "models" / "yolo11m.pt"
    pose_model_path: Path = REPO_ROOT / "models" / "yolo11n-pose.pt"
    tracker_config: str = "botsort.yaml"

    device: str = "auto"
    use_half: bool = False
    imgsz: int = 1280
    crop_imgsz: int = 640
    phone_conf: float = 0.25
    person_conf: float = 0.25
    nms_iou: float = 0.45

    # Secondary false-positive filtering (`hybrid`, `mobilenet`, `geometry`, `none`).
    filter_mode: str = "hybrid"
    crop_pad_ratio: float = 0.15
    pen_reject_conf: float = 0.35
    max_aspect_ratio: float = 4.2
    min_box_side_px: int = 8
    max_phone_area_ratio: float = 0.15
    pen_imagenet_labels: Tuple[str, ...] = (
        "ballpoint",
        "fountain pen",
        "quill",
        "rule",
        "paintbrush",
        "syringe",
    )

    # Person-phone spatial & pose association thresholds.
    bbox_expand_ratio: float = 0.12
    min_phone_overlap_ratio: float = 0.35
    pose_min_conf: float = 0.35
    hand_phone_dist_ratio: float = 0.42
    hand_face_dist_ratio: float = 0.55
    require_phone_detection: bool = True

    # Temporal smoothing & intermittent detector grace period.
    window_sec: float = 2.5
    min_confirm_frames: int = 3
    min_confirm_duration_sec: float = 0.4
    miss_grace_sec: float = 0.8
    inactive_reset_sec: float = 3.0
    max_events_per_student: int = 200
    extra_notes: str = field(default="", repr=False)
