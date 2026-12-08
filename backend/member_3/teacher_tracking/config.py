"""Configuration dataclasses for Member 3 Teacher Board & Movement Tracking."""

from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parents[3]


@dataclass
class TeacherTrackingConfig:
    """Configurable parameters for standalone teacher tracking and evaluation."""

    model_path: Path = REPO_ROOT / "models" / "yolo11n-pose.pt"
    tracker_config: str = "botsort.yaml"
    imgsz: int = 640
    person_conf: float = 0.25
    device: str = "auto"

    # Deterministic priority when two calibrated zones overlap spatially.
    zone_priority: Tuple[str, ...] = (
        "podium_area",
        "whiteboard_area",
        "student_area",
    )

    pose_min_confidence: float = 0.50
    board_reach_threshold: float = 0.15
    board_confirmation_time: float = 1.0
    board_max_gap_sec: float = 0.50

    # Track-ID recovery settings for headless video processing.
    loss_grace_sec: float = 2.5
    max_reacquire_dist_ratio: float = 0.18
    sample_stride: int = 1
    max_frames: Optional[int] = None
