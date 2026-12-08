"""Benchmark pretrained YOLO11 phone configurations strictly on verified samples."""

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
from ultralytics import YOLO

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.member_3.experiments.eval_common import read_image_safe  # noqa: E402
from backend.member_3.phone_detection.config import PhoneDetectionConfig  # noqa: E402
from backend.member_3.phone_detection.evaluation.metrics import (  # noqa: E402
    compute_phone_metrics,
    match_frame_predictions,
)
from backend.member_3.phone_detection.phone_detector import (  # noqa: E402
    PhoneCandidate,
    PhoneDetector,
    resolve_device,
)

DEFAULT_VERIFIED_CSV = (
    REPO_ROOT / "dataset" / "member_3" / "phone_detection" / "evaluation" / "verified" / "verified_samples.csv"
)


def load_verified_rows(csv_path: Path) -> List[Dict[str, str]]:
    """Load verified samples cleanly from CSV."""
    if not csv_path.is_file():
        return []
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        return [
            row
            for row in csv.DictReader(handle)
            if row.get("verification_status", "").strip().lower() == "verified"
            and row.get("object_label", "").strip().lower() in ("phone", "pen", "other", "uncertain")
        ]


def _load_unique_frames(rows: Sequence[Dict[str, str]]) -> Dict[str, np.ndarray]:
    frames: Dict[str, np.ndarray] = {}
    for r in rows:
        rel = r["frame_path"]
        if rel in frames:
            continue
        fp = Path(rel) if Path(rel).is_absolute() else (REPO_ROOT / rel)
        img = read_image_safe(fp)
        if img is not None:
            frames[rel] = img
    return frames


def _dedupe_candidates(cands: List[PhoneCandidate], iou_thresh: float = 0.45) -> List[PhoneCandidate]:
    from .metrics import compute_iou

    ordered = sorted(cands, key=lambda c: c.conf, reverse=True)
    kept: List[PhoneCandidate] = []
    for c in ordered:
        if any(compute_iou(c.bbox, k.bbox) >= iou_thresh for k in kept):
            continue
        kept.append(c)
    return kept


def benchmark_configurations(
    verified_rows: Sequence[Dict[str, str]],
    conf: float = 0.25,
    iou_thresh: float = 0.25,
    device: str = "auto",
) -> Dict[str, Any]:
    """Run all baseline & filtered configurations on the exact same verified frames."""
    frames = _load_unique_frames(verified_rows)
    resolved_dev = resolve_device(device)
    person_model = YOLO(str(REPO_ROOT / "models" / "yolo11n.pt"))

    # Pre-extract person bounding boxes once for person-crop configuration comparison.
    person_boxes_by_frame: Dict[str, List[List[float]]] = {}
    for rel, frame in frames.items():
        res = person_model.predict(frame, classes=[0], conf=0.25, imgsz=640, device=resolved_dev, verbose=False)[0]
        person_boxes_by_frame[rel] = (
            res.boxes.xyxy.cpu().numpy().tolist() if res.boxes is not None and len(res.boxes) > 0 else []
        )

    configs = [
        (
            "yolo11n_640",
            PhoneDetectionConfig(
                yolo_model_path=REPO_ROOT / "models" / "yolo11n.pt",
                imgsz=640,
                phone_conf=conf,
                filter_mode="none",
                device=resolved_dev,
            ),
            False,
        ),
        (
            "yolo11m_640",
            PhoneDetectionConfig(
                yolo_model_path=REPO_ROOT / "models" / "yolo11m.pt",
                imgsz=640,
                phone_conf=conf,
                filter_mode="none",
                device=resolved_dev,
            ),
            False,
        ),
        (
            "yolo11m_1280",
            PhoneDetectionConfig(
                yolo_model_path=REPO_ROOT / "models" / "yolo11m.pt",
                imgsz=1280,
                phone_conf=conf,
                filter_mode="none",
                device=resolved_dev,
            ),
            False,
        ),
        (
            "yolo11m_person_crop",
            PhoneDetectionConfig(
                yolo_model_path=REPO_ROOT / "models" / "yolo11m.pt",
                crop_imgsz=640,
                phone_conf=conf,
                filter_mode="none",
                device=resolved_dev,
            ),
            True,
        ),
        (
            "yolo11m_1280_hybrid_filter",
            PhoneDetectionConfig(
                yolo_model_path=REPO_ROOT / "models" / "yolo11m.pt",
                imgsz=1280,
                phone_conf=conf,
                filter_mode="hybrid",
                device=resolved_dev,
            ),
            False,
        ),
    ]

    results: Dict[str, Any] = {}
    for name, cfg, use_person_crops in configs:
        det = PhoneDetector(config=cfg)
        preds_by_frame: Dict[str, List[PhoneCandidate]] = {}
        for rel, frame in frames.items():
            if use_person_crops:
                crop_cands: List[PhoneCandidate] = []
                for pbox in person_boxes_by_frame[rel]:
                    crop_cands.extend(det.detect_in_person_crop(frame, pbox, conf=conf))
                preds_by_frame[rel] = _dedupe_candidates(crop_cands)
            else:
                preds_by_frame[rel] = det.detect_frame(frame, conf=conf)

        matched = match_frame_predictions(verified_rows, preds_by_frame, iou_thresh=iou_thresh, only_passed_filters=True)
        results[name] = compute_phone_metrics(matched)

    return {
        "status": "evaluated",
        "device": resolved_dev,
        "conf_threshold": conf,
        "iou_threshold": iou_thresh,
        "verified_input_rows": len(verified_rows),
        "unique_frames": len(frames),
        "configurations": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate pretrained phone detectors on verified ground truth.")
    parser.add_argument("--verified-csv", default=str(DEFAULT_VERIFIED_CSV), help="Path to verified_samples.csv.")
    parser.add_argument("--conf", type=float, default=0.25, help="YOLO confidence threshold.")
    parser.add_argument("--iou", type=float, default=0.25, help="IoU threshold for matching verified boxes.")
    parser.add_argument("--device", default="auto", help="Device ('auto', '0', 'cpu').")
    parser.add_argument("--output-json", default=None, help="Optional JSON output report path.")
    args = parser.parse_args()

    verified_rows = load_verified_rows(Path(args.verified_csv))
    evaluable = [r for r in verified_rows if r.get("object_label", "").lower() in ("phone", "pen", "other")]
    if not evaluable:
        report = {
            "status": "not_yet_evaluated",
            "verified_rows_found": len(verified_rows),
            "reason": "verified_samples.csv contains 0 manually verified phone/pen/other ground-truth rows.",
            "next_step": "Run `C:\\Users\\Muneeb\\miniconda3\\envs\\bsaigpu\\python.exe backend\\member_3\\experiments\\annotate_phone_eval.py --tier primary` first.",
        }
        print(json.dumps(report, indent=2))
        return

    report = benchmark_configurations(verified_rows, conf=args.conf, iou_thresh=args.iou, device=args.device)
    if args.output_json:
        out_p = Path(args.output_json)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
