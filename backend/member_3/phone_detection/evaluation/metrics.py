"""Precision, recall, F1, false-positive, and pen-confusion metrics for Phone Detection."""

import collections
from typing import Any, Dict, List, Sequence

from ..phone_detector import PhoneCandidate


def compute_iou(box_a: Sequence[float], box_b: Sequence[float]) -> float:
    """Compute IoU between two xyxy bounding boxes."""
    ix1 = max(float(box_a[0]), float(box_b[0]))
    iy1 = max(float(box_a[1]), float(box_b[1]))
    ix2 = min(float(box_a[2]), float(box_b[2]))
    iy2 = min(float(box_a[3]), float(box_b[3]))
    iw = max(0.0, ix2 - ix1)
    ih = max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0.0:
        return 0.0
    area_a = max(1.0, (float(box_a[2]) - float(box_a[0])) * (float(box_a[3]) - float(box_a[1])))
    area_b = max(1.0, (float(box_b[2]) - float(box_b[0])) * (float(box_b[3]) - float(box_b[1])))
    return inter / (area_a + area_b - inter)


def _summarize_subset(records: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    tp = fp = fn = tn = 0
    pen_total = pen_fp = 0
    other_total = other_fp = 0

    for rec in records:
        gt = rec["gt_label"]
        pred = bool(rec["pred_phone"])
        if gt == "phone":
            if pred:
                tp += 1
            else:
                fn += 1
        elif gt in ("pen", "other"):
            if gt == "pen":
                pen_total += 1
                if pred:
                    pen_fp += 1
            else:
                other_total += 1
                if pred:
                    other_fp += 1
            if pred:
                fp += 1
            else:
                tn += 1

    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    fpr = fp / (fp + tn) if (fp + tn) > 0 else 0.0
    miss_rate = fn / (tp + fn) if (tp + fn) > 0 else 0.0
    pen_fp_rate = pen_fp / pen_total if pen_total > 0 else 0.0
    other_fp_rate = other_fp / other_total if other_total > 0 else 0.0

    return {
        "samples": len(records),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "false_positive_rate": round(fpr, 4),
        "miss_rate": round(miss_rate, 4),
        "pen_total": pen_total,
        "pen_fp": pen_fp,
        "pen_fp_rate": round(pen_fp_rate, 4),
        "other_total": other_total,
        "other_fp": other_fp,
        "other_fp_rate": round(other_fp_rate, 4),
    }


def compute_phone_metrics(records: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Compute overall + primary vs supplementary + per-source metrics, excluding `uncertain`."""
    valid = [r for r in records if r["gt_label"] in ("phone", "pen", "other")]
    excluded_uncertain = sum(1 for r in records if r["gt_label"] == "uncertain")

    by_tier_groups: Dict[str, List[Dict[str, Any]]] = collections.defaultdict(list)
    by_source_groups: Dict[str, List[Dict[str, Any]]] = collections.defaultdict(list)
    for rec in valid:
        by_tier_groups[rec.get("priority_tier", "unknown")].append(rec)
        by_source_groups[rec.get("original_source", "unknown")].append(rec)

    return {
        "evaluated_samples": len(valid),
        "excluded_uncertain": excluded_uncertain,
        "overall": _summarize_subset(valid),
        "by_priority_tier": {k: _summarize_subset(v) for k, v in sorted(by_tier_groups.items())},
        "by_original_source": {k: _summarize_subset(v) for k, v in sorted(by_source_groups.items())},
    }


def match_frame_predictions(
    gt_rows: Sequence[Dict[str, str]],
    predictions_by_frame: Dict[str, Sequence[PhoneCandidate]],
    iou_thresh: float = 0.25,
    only_passed_filters: bool = True,
) -> List[Dict[str, Any]]:
    """Match frame-level predictions against verified GT boxes (`phone`, `pen`, `other`)."""
    records: List[Dict[str, Any]] = []
    for row in gt_rows:
        gt_label = row.get("object_label", "unlabeled").strip().lower()
        if gt_label not in ("phone", "pen", "other", "uncertain"):
            continue
        if row.get("verification_status", "").strip().lower() != "verified":
            continue

        gt_box = (
            float(row["bbox_x1"]),
            float(row["bbox_y1"]),
            float(row["bbox_x2"]),
            float(row["bbox_y2"]),
        )
        cands = [
            c
            for c in predictions_by_frame.get(row["frame_path"], ())
            if (c.filter_passed or not only_passed_filters)
        ]

        best_iou = 0.0
        best_conf = 0.0
        for cand in cands:
            iou = compute_iou(gt_box, cand.bbox)
            if iou >= iou_thresh and (iou > best_iou or cand.conf > best_conf):
                best_iou = iou
                best_conf = cand.conf

        records.append(
            {
                "sample_id": row["sample_id"],
                "priority_tier": row.get("priority_tier", "unknown"),
                "original_source": row.get("original_source", "unknown"),
                "source_group": row.get("source_group", "unknown"),
                "gt_label": gt_label,
                "pred_phone": best_iou >= iou_thresh,
                "matched_iou": round(best_iou, 4),
                "matched_conf": round(best_conf, 4),
            }
        )
    return records
