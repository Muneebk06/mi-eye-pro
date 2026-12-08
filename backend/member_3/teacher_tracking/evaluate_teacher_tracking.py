"""Evaluation metrics and CLI harness for Member 3 Teacher Board & Movement Tracking."""

import argparse
import collections
import csv
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


def compute_teacher_metrics(
    frame_records: Sequence[Dict[str, Any]],
    pred_durations: Dict[str, float],
    gt_durations: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """Compute zone accuracy, confusion matrix, board usage PRF1, and duration MAE.

    Each entry in `frame_records` must provide `gt_zone`, `pred_zone`,
    `gt_board` (bool), and `pred_board` (bool | None -> coerced to False if None).
    """
    if not frame_records:
        raise ValueError("Cannot compute teacher metrics with 0 ground-truth records.")

    zone_correct = 0
    confusion: Dict[str, Dict[str, int]] = collections.defaultdict(lambda: collections.Counter())
    tp = fp = fn = tn = 0

    for row in frame_records:
        gz = row["gt_zone"]
        pz = row["pred_zone"]
        if gz == pz:
            zone_correct += 1
        confusion[gz][pz] += 1

        gb = bool(row["gt_board"])
        pb = bool(row["pred_board"] is True)
        if gb and pb:
            tp += 1
        elif (not gb) and pb:
            fp += 1
        elif gb and (not pb):
            fn += 1
        else:
            tn += 1

    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

    duration_errors: Dict[str, float] = {}
    mae_sec: Optional[float] = None
    if gt_durations:
        zones = sorted(set(gt_durations.keys()) | {"whiteboard_area", "podium_area", "student_area", "other"})
        abs_errs = []
        for z in zones:
            err = abs(float(pred_durations.get(z, 0.0)) - float(gt_durations.get(z, 0.0)))
            duration_errors[z] = round(err, 3)
            if z in gt_durations:
                abs_errs.append(err)
        if abs_errs:
            mae_sec = round(sum(abs_errs) / len(abs_errs), 3)

    return {
        "frames_evaluated": len(frame_records),
        "zone_accuracy": round(zone_correct / len(frame_records), 4),
        "zone_confusion_matrix": {k: dict(v) for k, v in confusion.items()},
        "board_usage": {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "tn": tn,
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(f1, 4),
        },
        "duration_abs_error_sec": duration_errors,
        "duration_mae_sec": mae_sec,
    }


def evaluate_from_gt_csv(gt_csv: Path, summary_json: Optional[Path] = None) -> Dict[str, Any]:
    """Evaluate predictions stored against a ground-truth CSV if available."""
    with gt_csv.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    records = [
        {
            "gt_zone": r["gt_zone"],
            "pred_zone": r["pred_zone"],
            "gt_board": r["gt_board"].strip().lower() == "true",
            "pred_board": r["pred_board"].strip().lower() == "true",
        }
        for r in rows
    ]
    pred_durations: Dict[str, float] = {}
    if summary_json and summary_json.is_file():
        pred_durations = json.loads(summary_json.read_text(encoding="utf-8")).get("durations", {})
    return compute_teacher_metrics(records, pred_durations)


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate Teacher Tracking outputs against GT CSV.")
    parser.add_argument("--gt-csv", help="Path to verified ground-truth CSV with pred/gt columns.")
    parser.add_argument("--summary-json", help="Optional teacher session JSON output.")
    args = parser.parse_args()

    if not args.gt_csv or not Path(args.gt_csv).is_file():
        print(
            json.dumps(
                {
                    "status": "not_yet_evaluated",
                    "reason": "No verified teacher ground-truth CSV present in dataset/member_3/teacher_tracking/ground_truth/.",
                },
                indent=2,
            )
        )
        return

    report = evaluate_from_gt_csv(Path(args.gt_csv), Path(args.summary_json) if args.summary_json else None)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
