"""Shared Unicode-safe image, geometry, and manifest persistence helpers."""

import csv
import json
import os
import shutil
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[3]
DATASET_ROOT = REPO_ROOT / "dataset"
MODELS_ROOT = REPO_ROOT / "models"
EVAL_ROOT = DATASET_ROOT / "member_3" / "phone_detection" / "evaluation"
CORRECTIONS_SRC = DATASET_ROOT / "member_3" / "reports" / "metadata_corrections.csv"

MANIFEST_FIELDS = [
    "sample_id",
    "priority_tier",
    "original_source",
    "source_group",
    "source_video_or_sequence",
    "source_path",
    "frame_path",
    "crop_path",
    "timestamp_sec",
    "frame_w",
    "frame_h",
    "bbox_x1",
    "bbox_y1",
    "bbox_x2",
    "bbox_y2",
    "bbox_xyxy",
    "candidate_hint",
    "object_label",
    "activity_label",
    "yolo11n_conf",
    "yolo11m_conf",
    "yolo11n_class",
    "yolo11m_class",
    "manual_box",
    "verification_status",
    "reviewed_at",
    "notes",
]


def repo_rel(path: Path) -> str:
    """Return a POSIX path relative to the repository root, or POSIX path if external."""
    resolved = path.resolve()
    root_resolved = REPO_ROOT.resolve()
    if resolved.is_relative_to(root_resolved):
        return resolved.relative_to(root_resolved).as_posix()
    return resolved.as_posix()


def from_repo_rel(rel_path: str) -> Path:
    """Resolve a repository-relative POSIX path back to an absolute Path."""
    p = Path(rel_path)
    return p if p.is_absolute() else (REPO_ROOT / p)


def read_image_safe(path: Path) -> Optional[np.ndarray]:
    """Read an image reliably on Windows even when paths contain Unicode characters."""
    if not path.is_file():
        return None
    buf = np.fromfile(str(path), dtype=np.uint8)
    if buf.size == 0:
        return None
    return cv2.imdecode(buf, cv2.IMREAD_COLOR)


def write_image_safe(path: Path, image: np.ndarray, quality: int = 95) -> None:
    """Write a JPEG image reliably via memory buffer + `.tofile()`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    ok, encoded = cv2.imencode(".jpg", image, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    if not ok:
        raise RuntimeError(f"Failed to encode JPEG for {path}")
    encoded.tofile(str(path))


def clip_box(x1: float, y1: float, x2: float, y2: float, w: int, h: int) -> Tuple[int, int, int, int]:
    """Clamp xyxy box coordinates safely inside image boundaries [0..w, 0..h]."""
    ix1 = max(0, min(w - 2, int(round(x1))))
    iy1 = max(0, min(h - 2, int(round(y1))))
    ix2 = max(ix1 + 1, min(w, int(round(x2))))
    iy2 = max(iy1 + 1, min(h, int(round(y2))))
    return ix1, iy1, ix2, iy2


def make_padded_crop(
    image: np.ndarray,
    box: Tuple[int, int, int, int],
    pad_ratio: float = 0.45,
    min_pad: int = 28,
) -> np.ndarray:
    """Extract a contextual crop around `box` for crisp human inspection."""
    h, w = image.shape[:2]
    x1, y1, x2, y2 = box
    bw = max(1, x2 - x1)
    bh = max(1, y2 - y1)
    pad = max(min_pad, int(round(max(bw, bh) * pad_ratio)))
    cx1 = max(0, x1 - pad)
    cy1 = max(0, y1 - pad)
    cx2 = min(w, x2 + pad)
    cy2 = min(h, y2 + pad)
    return image[cy1:cy2, cx1:cx2].copy()


def write_csv_atomic(path: Path, rows: List[Dict[str, str]]) -> None:
    """Write CSV atomically via a temporary file and `os.replace` to prevent corruption."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".csv.tmp")
    with tmp_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=MANIFEST_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    os.replace(tmp_path, path)


def read_manifest(path: Path) -> List[Dict[str, str]]:
    """Load an evaluation CSV manifest into a list of row dicts."""
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def sync_manifest_views(
    rows: List[Dict[str, str]],
    eval_root: Path = EVAL_ROOT,
    summary: Optional[Dict] = None,
) -> None:
    """Sync master manifest, primary/supplementary splits, and separate verified CSV views."""
    write_csv_atomic(eval_root / "evaluation_manifest.csv", rows)
    write_csv_atomic(
        eval_root / "primary" / "primary_candidates.csv",
        [r for r in rows if r["priority_tier"] == "primary"],
    )
    write_csv_atomic(
        eval_root / "supplementary" / "supplementary_candidates.csv",
        [r for r in rows if r["priority_tier"] == "supplementary"],
    )

    verified = [r for r in rows if r["verification_status"] == "verified"]
    write_csv_atomic(eval_root / "verified" / "verified_samples.csv", verified)
    write_csv_atomic(
        eval_root / "verified" / "primary_verified.csv",
        [r for r in verified if r["priority_tier"] == "primary"],
    )
    write_csv_atomic(
        eval_root / "verified" / "supplementary_verified.csv",
        [r for r in verified if r["priority_tier"] == "supplementary"],
    )

    if CORRECTIONS_SRC.is_file():
        eval_root.mkdir(parents=True, exist_ok=True)
        shutil.copy2(CORRECTIONS_SRC, eval_root / "metadata_corrections.csv")

    if summary is not None:
        summary_path = eval_root / "evaluation_summary.json"
        tmp = summary_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        os.replace(tmp, summary_path)
