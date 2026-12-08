"""Interactive OpenCV annotation tool for Member 3 phone evaluation candidates.

Features:
- Displays full classroom frame (left) + enlarged candidate crop with context (right).
- Supports keyboard classification:
    P/p: Phone | N/n: Pen | O/o: Other | U/u: Uncertain | S/s: Skip | B/b: Back | Q/q: Save & Quit
- Optional activity tags via 1-6 (0 clears): active_phone_use, holding_phone,
  unused_phone_on_desk, writing_with_pen, touching_face_or_hair, unclear_or_other.
- Mouse left-click drag on full frame draws a manual box for missed objects:
    * Press P/N/O/U to insert it as a NEW verified manual candidate and advance.
    * Press R/r (or Enter) to replace the current candidate's bounding box instead.
    * Press C/c (or Esc) to discard an unconfirmed draft box.
- Auto-saves atomically after every label/box update and resumes at first unverified item.
"""

import argparse
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

THIS_DIR = Path(__file__).resolve().parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

from eval_common import (  # noqa: E402
    EVAL_ROOT,
    clip_box,
    from_repo_rel,
    make_padded_crop,
    read_image_safe,
    read_manifest,
    repo_rel,
    sync_manifest_views,
    write_image_safe,
)

WINDOW_NAME = "MEye-Pro Member 3 - Phone Evaluation Annotator"

LABEL_KEYS = {
    ord("p"): "phone",
    ord("P"): "phone",
    ord("n"): "pen",
    ord("N"): "pen",
    ord("o"): "other",
    ord("O"): "other",
    ord("u"): "uncertain",
    ord("U"): "uncertain",
}

ACTIVITY_KEYS = {
    ord("1"): "active_phone_use",
    ord("2"): "holding_phone",
    ord("3"): "unused_phone_on_desk",
    ord("4"): "writing_with_pen",
    ord("5"): "touching_face_or_hair",
    ord("6"): "unclear_or_other",
    ord("0"): "unlabeled",
}

LABEL_COLORS = {
    "phone": (60, 220, 60),
    "pen": (255, 190, 60),
    "other": (0, 165, 255),
    "uncertain": (220, 80, 220),
    "unlabeled": (0, 235, 255),
}

FRAME_PANE_W = 920
FRAME_PANE_H = 680
CROP_PANE_W = 460
CROP_PANE_H = 420
INFO_H = 260
CANVAS_W = FRAME_PANE_W + CROP_PANE_W
CANVAS_H = FRAME_PANE_H


class FrameMapping:
    """Tracks letterbox scale/offset for converting mouse coordinates to source image pixels."""

    def __init__(self, img_w: int, img_h: int, pane_w: int, pane_h: int) -> None:
        self.img_w = img_w
        self.img_h = img_h
        scale = min(pane_w / max(1, img_w), pane_h / max(1, img_h))
        self.scale = scale
        self.disp_w = max(1, int(round(img_w * scale)))
        self.disp_h = max(1, int(round(img_h * scale)))
        self.off_x = (pane_w - self.disp_w) // 2
        self.off_y = (pane_h - self.disp_h) // 2

    def to_image_xy(self, disp_x: int, disp_y: int) -> Tuple[int, int]:
        ix = int(round((disp_x - self.off_x) / self.scale))
        iy = int(round((disp_y - self.off_y) / self.scale))
        return max(0, min(self.img_w - 1, ix)), max(0, min(self.img_h - 1, iy))

    def to_disp_rect(self, box: Tuple[int, int, int, int]) -> Tuple[int, int, int, int]:
        x1, y1, x2, y2 = box
        dx1 = self.off_x + int(round(x1 * self.scale))
        dy1 = self.off_y + int(round(y1 * self.scale))
        dx2 = self.off_x + int(round(x2 * self.scale))
        dy2 = self.off_y + int(round(y2 * self.scale))
        return dx1, dy1, dx2, dy2


class AnnotatorState:
    """Holds mutable manifest rows, navigation state, and active mouse draft box."""

    def __init__(
        self,
        rows: List[Dict[str, str]],
        active_indices: List[int],
        eval_root: Path,
        resume: bool = True,
    ) -> None:
        self.rows = rows
        self.active_indices = active_indices
        self.eval_root = eval_root
        self.pos = 0
        if resume:
            for idx, ridx in enumerate(active_indices):
                if rows[ridx]["verification_status"] == "unverified":
                    self.pos = idx
                    break

        self.dragging = False
        self.drag_start: Optional[Tuple[int, int]] = None
        self.drag_end: Optional[Tuple[int, int]] = None
        self.draft_box: Optional[Tuple[int, int, int, int]] = None
        self.last_mapping: Optional[FrameMapping] = None
        self.status_banner: str = ""

    @property
    def current_row(self) -> Dict[str, str]:
        return self.rows[self.active_indices[self.pos]]

    def clear_draft(self) -> None:
        self.dragging = False
        self.drag_start = None
        self.drag_end = None
        self.draft_box = None

    def next_manual_id(self, priority_tier: str) -> str:
        prefix = "EV_PRI_M" if priority_tier == "primary" else "EV_SUP_M"
        existing = {r["sample_id"] for r in self.rows}
        idx = 1
        while f"{prefix}{idx:03d}" in existing:
            idx += 1
        return f"{prefix}{idx:03d}"

    def save(self) -> None:
        sync_manifest_views(self.rows, eval_root=self.eval_root)

    def apply_label(self, label: str) -> bool:
        """Apply P/N/O/U label either to a newly drawn manual box or the current sample."""
        now_str = datetime.now().isoformat(timespec="seconds")
        row = self.current_row
        if self.draft_box is not None:
            frame = read_image_safe(from_repo_rel(row["frame_path"]))
            if frame is None:
                self.status_banner = "Error: missing source frame for manual crop."
                return False
            h, w = frame.shape[:2]
            box = clip_box(*self.draft_box, w=w, h=h)
            new_id = self.next_manual_id(row["priority_tier"])
            crop_out = self.eval_root / row["priority_tier"] / "crops" / f"{new_id}.jpg"
            write_image_safe(crop_out, make_padded_crop(frame, box))
            new_row = {
                "sample_id": new_id,
                "priority_tier": row["priority_tier"],
                "original_source": row["original_source"],
                "source_group": row["source_group"],
                "source_video_or_sequence": row["source_video_or_sequence"],
                "source_path": row["source_path"],
                "frame_path": row["frame_path"],
                "crop_path": repo_rel(crop_out),
                "timestamp_sec": row["timestamp_sec"],
                "frame_w": str(w),
                "frame_h": str(h),
                "bbox_x1": str(box[0]),
                "bbox_y1": str(box[1]),
                "bbox_x2": str(box[2]),
                "bbox_y2": str(box[3]),
                "bbox_xyxy": f"{box[0]},{box[1]},{box[2]},{box[3]}",
                "candidate_hint": "manual_missed_object",
                "object_label": label,
                "activity_label": row["activity_label"] if row["activity_label"] != "unlabeled" else "unlabeled",
                "yolo11n_conf": "0.0000",
                "yolo11m_conf": "0.0000",
                "yolo11n_class": "none",
                "yolo11m_class": "none",
                "manual_box": "true",
                "verification_status": "verified",
                "reviewed_at": now_str,
                "notes": f"Manually drawn missed-object box anchored from {row['sample_id']}.",
            }
            insert_master_idx = self.active_indices[self.pos] + 1
            self.rows.insert(insert_master_idx, new_row)
            # Shift any active indices >= insert_master_idx by +1 and insert new item after current.
            self.active_indices = [
                i + 1 if i >= insert_master_idx else i for i in self.active_indices
            ]
            self.active_indices.insert(self.pos + 1, insert_master_idx)
            self.clear_draft()
            self.pos = min(self.pos + 1, len(self.active_indices) - 1)
            self.save()
            self.status_banner = f"Added manual {new_id} as [{label}] & saved."
            return True

        row["object_label"] = label
        row["verification_status"] = "verified"
        row["reviewed_at"] = now_str
        self.save()
        self.status_banner = f"Saved {row['sample_id']} -> {label}"
        if self.pos < len(self.active_indices) - 1:
            self.pos += 1
        return True

    def replace_current_box_with_draft(self) -> bool:
        """Replace current sample bounding box with drawn draft box and regenerate crop."""
        if self.draft_box is None:
            return False
        row = self.current_row
        frame = read_image_safe(from_repo_rel(row["frame_path"]))
        if frame is None:
            return False
        h, w = frame.shape[:2]
        box = clip_box(*self.draft_box, w=w, h=h)
        crop_out = from_repo_rel(row["crop_path"])
        write_image_safe(crop_out, make_padded_crop(frame, box))
        row["bbox_x1"], row["bbox_y1"], row["bbox_x2"], row["bbox_y2"] = map(str, box)
        row["bbox_xyxy"] = f"{box[0]},{box[1]},{box[2]},{box[3]}"
        row["manual_box"] = "true"
        self.clear_draft()
        self.save()
        self.status_banner = f"Updated bbox for {row['sample_id']} (press P/N/O/U to verify)."
        return True

    def skip_current(self) -> None:
        row = self.current_row
        row["verification_status"] = "skipped"
        row["reviewed_at"] = datetime.now().isoformat(timespec="seconds")
        self.clear_draft()
        self.save()
        self.status_banner = f"Skipped {row['sample_id']}"
        if self.pos < len(self.active_indices) - 1:
            self.pos += 1

    def previous_sample(self) -> None:
        self.clear_draft()
        if self.pos > 0:
            self.pos -= 1
            self.status_banner = f"Moved back to {self.current_row['sample_id']}"
        else:
            self.status_banner = "Already at first sample."

    def set_activity(self, activity: str) -> None:
        self.current_row["activity_label"] = activity
        self.save()
        self.status_banner = f"Activity -> {activity}"


def render_annotation_canvas(state: AnnotatorState) -> np.ndarray:
    """Compose side-by-side full classroom frame + enlarged crop + status HUD."""
    canvas = np.full((CANVAS_H, CANVAS_W, 3), 26, dtype=np.uint8)
    row = state.current_row
    frame = read_image_safe(from_repo_rel(row["frame_path"]))
    if frame is None:
        cv2.putText(canvas, f"Missing frame: {row['frame_path']}", (40, 120), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)
        return canvas

    fh, fw = frame.shape[:2]
    mapping = FrameMapping(fw, fh, FRAME_PANE_W, FRAME_PANE_H)
    state.last_mapping = mapping

    resized = cv2.resize(frame, (mapping.disp_w, mapping.disp_h), interpolation=cv2.INTER_AREA)
    canvas[mapping.off_y : mapping.off_y + mapping.disp_h, mapping.off_x : mapping.off_x + mapping.disp_w] = resized

    # Draw subtle outlines for sibling candidates on the same frame.
    cur_frame_path = row["frame_path"]
    for idx in state.active_indices:
        other = state.rows[idx]
        if other["frame_path"] != cur_frame_path or other["sample_id"] == row["sample_id"]:
            continue
        ox1, oy1, ox2, oy2 = mapping.to_disp_rect(
            (int(other["bbox_x1"]), int(other["bbox_y1"]), int(other["bbox_x2"]), int(other["bbox_y2"]))
        )
        cv2.rectangle(canvas, (ox1, oy1), (ox2, oy2), (110, 110, 110), 1)

    # Highlight current candidate box.
    cur_box = (int(row["bbox_x1"]), int(row["bbox_y1"]), int(row["bbox_x2"]), int(row["bbox_y2"]))
    dx1, dy1, dx2, dy2 = mapping.to_disp_rect(cur_box)
    color = LABEL_COLORS.get(row["object_label"], (0, 235, 255))
    cv2.rectangle(canvas, (dx1, dy1), (dx2, dy2), color, 2)
    cv2.putText(
        canvas,
        f"{row['sample_id']} [{row['object_label']}]",
        (dx1, max(20, dy1 - 8)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.55,
        color,
        2,
    )

    # Draw active/draft manual box if user dragged on the left pane.
    preview_box = cur_box
    if state.dragging and state.drag_start and state.drag_end:
        p1, p2 = state.drag_start, state.drag_end
        rx1, ry1 = min(p1[0], p2[0]), min(p1[1], p2[1])
        rx2, ry2 = max(p1[0], p2[0]), max(p1[1], p2[1])
        cv2.rectangle(canvas, (rx1, ry1), (rx2, ry2), (0, 255, 180), 2)
        ix1, iy1 = mapping.to_image_xy(rx1, ry1)
        ix2, iy2 = mapping.to_image_xy(rx2, ry2)
        if ix2 - ix1 >= 6 and iy2 - iy1 >= 6:
            preview_box = (ix1, iy1, ix2, iy2)
    elif state.draft_box is not None:
        mx1, my1, mx2, my2 = mapping.to_disp_rect(state.draft_box)
        cv2.rectangle(canvas, (mx1, my1), (mx2, my2), (0, 255, 180), 2)
        cv2.putText(canvas, "NEW MANUAL BOX", (mx1, max(20, my1 - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 180), 2)
        preview_box = state.draft_box

    # Render enlarged candidate crop in right-top pane with tight inner box indicator.
    x1, y1, x2, y2 = preview_box
    pad = max(28, int(round(max(x2 - x1, y2 - y1) * 0.45)))
    cx1, cy1 = max(0, x1 - pad), max(0, y1 - pad)
    cx2, cy2 = min(fw, x2 + pad), min(fh, y2 + pad)
    crop_ctx = frame[cy1:cy2, cx1:cx2].copy()
    cv2.rectangle(crop_ctx, (x1 - cx1, y1 - cy1), (x2 - cx1, y2 - cy1), (0, 255, 180) if state.draft_box else color, 2)

    ch, cw = crop_ctx.shape[:2]
    c_scale = min((CROP_PANE_W - 24) / max(1, cw), (CROP_PANE_H - 36) / max(1, ch))
    nw, nh = max(1, int(round(cw * c_scale))), max(1, int(round(ch * c_scale)))
    crop_resized = cv2.resize(crop_ctx, (nw, nh), interpolation=cv2.INTER_CUBIC if c_scale > 1 else cv2.INTER_AREA)
    ox = FRAME_PANE_W + (CROP_PANE_W - nw) // 2
    oy = 28 + (CROP_PANE_H - 36 - nh) // 2
    canvas[oy : oy + nh, ox : ox + nw] = crop_resized
    cv2.putText(canvas, "Enlarged Candidate Crop", (FRAME_PANE_W + 14, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (215, 225, 235), 1)

    # Render progress & instructions HUD in right-bottom pane.
    hx = FRAME_PANE_W + 14
    hy = CROP_PANE_H + 16
    cv2.line(canvas, (FRAME_PANE_W, 0), (FRAME_PANE_W, CANVAS_H), (70, 70, 70), 1)
    cv2.line(canvas, (FRAME_PANE_W, CROP_PANE_H), (CANVAS_W, CROP_PANE_H), (70, 70, 70), 1)

    total = len(state.active_indices)
    verified_n = sum(1 for i in state.active_indices if state.rows[i]["verification_status"] == "verified")
    skipped_n = sum(1 for i in state.active_indices if state.rows[i]["verification_status"] == "skipped")
    remain_n = total - verified_n - skipped_n

    ts_disp = f"{row['timestamp_sec']}s" if row["timestamp_sec"] else "-"
    hud_lines = [
        (f"Sample {state.pos + 1}/{total} | ID: {row['sample_id']} ({row['priority_tier']})", (255, 255, 255)),
        (f"Verified: {verified_n} | Unverified: {remain_n} | Skipped: {skipped_n}", (130, 230, 150)),
        (f"Source: {row['original_source']} | ts={ts_disp}", (200, 210, 220)),
        (f"Group: {row['source_group']} | Hint: {row['candidate_hint']}", (200, 210, 220)),
        (f"YOLO11n={row['yolo11n_conf']} ({row['yolo11n_class']}) | 11m={row['yolo11m_conf']} ({row['yolo11m_class']})", (180, 220, 255)),
        (f"Label: {row['object_label'].upper()} | Activity: {row['activity_label']} | Status: {row['verification_status']}", color),
        ("Keys: [P]hone [N]Pen [O]ther [U]ncertain [S]kip [B]ack [Q]Save&Quit", (245, 225, 130)),
        ("Activity [1-6,0]: 1Use 2Hold 3Desk 4Write 5Face 6Other 0Clr", (190, 200, 210)),
        ("Mouse drag left image -> [P/N/O/U]=Add New | [R]=Replace Box | [C]=Cancel", (150, 240, 220)),
    ]
    for idx, (text, txt_color) in enumerate(hud_lines):
        cv2.putText(canvas, text[:64], (hx, hy + idx * 22), cv2.FONT_HERSHEY_SIMPLEX, 0.45, txt_color, 1)

    if state.status_banner:
        cv2.putText(canvas, state.status_banner[:62], (hx, CANVAS_H - 14), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (90, 255, 170), 1)
    return canvas


def handle_key(state: AnnotatorState, key: int) -> bool:
    """Process one OpenCV keycode cleanly; return False to quit."""
    k = key & 0xFF
    if k in (ord("q"), ord("Q")):
        state.save()
        return False
    if k in LABEL_KEYS:
        state.apply_label(LABEL_KEYS[k])
        return True
    if k in ACTIVITY_KEYS:
        state.set_activity(ACTIVITY_KEYS[k])
        return True
    if k in (ord("s"), ord("S")):
        state.skip_current()
        return True
    if k in (ord("b"), ord("B")):
        state.previous_sample()
        return True
    if k in (ord("r"), ord("R"), 13):  # R or Enter replaces current box with drawn draft box.
        state.replace_current_box_with_draft()
        return True
    if k in (ord("c"), ord("C"), 27):  # C or Esc discards draft box only.
        state.clear_draft()
        state.status_banner = "Cancelled manual box draft."
        return True
    return True


def make_mouse_callback(state: AnnotatorState):
    """Create OpenCV mouse callback anchored to `state.last_mapping`."""
    def on_mouse(event: int, x: int, y: int, _flags: int, _param) -> None:
        if x >= FRAME_PANE_W or state.last_mapping is None:
            return
        if event == cv2.EVENT_LBUTTONDOWN:
            state.dragging = True
            state.drag_start = (x, y)
            state.drag_end = (x, y)
        elif event == cv2.EVENT_MOUSEMOVE and state.dragging:
            state.drag_end = (x, y)
        elif event == cv2.EVENT_LBUTTONUP and state.dragging:
            state.dragging = False
            state.drag_end = (x, y)
            if state.drag_start is not None:
                x1, y1 = state.last_mapping.to_image_xy(*state.drag_start)
                x2, y2 = state.last_mapping.to_image_xy(x, y)
                bx1, bx2 = min(x1, x2), max(x1, x2)
                by1, by2 = min(y1, y2), max(y1, y2)
                if bx2 - bx1 >= 6 and by2 - by1 >= 6:
                    state.draft_box = (bx1, by1, bx2, by2)
                    state.status_banner = "Manual box ready: press P/N/O/U to add new, R to replace, C to cancel."

    return on_mouse


def filter_active_indices(rows: List[Dict[str, str]], tier: str, status_filter: str) -> List[int]:
    """Select row indices matching CLI `--tier` and `--status` without breaking master saves."""
    indices = []
    for idx, row in enumerate(rows):
        if tier != "all" and row["priority_tier"] != tier:
            continue
        if status_filter != "all" and row["verification_status"] != status_filter:
            continue
        indices.append(idx)
    return indices


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="OpenCV annotation tool for Member 3 phone evaluation candidates.")
    parser.add_argument(
        "--manifest",
        default=str(EVAL_ROOT / "evaluation_manifest.csv"),
        help="Path to evaluation_manifest.csv.",
    )
    parser.add_argument("--tier", choices=["all", "primary", "supplementary"], default="all")
    parser.add_argument("--status", choices=["all", "unverified", "verified", "skipped"], default="all")
    parser.add_argument("--no-resume", action="store_true", help="Start from index 0 instead of first unverified row.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    manifest_path = Path(args.manifest)
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Manifest not found: {manifest_path}. Run prepare_phone_eval.py first.")

    rows = read_manifest(manifest_path)
    active = filter_active_indices(rows, args.tier, args.status)
    if not active:
        print(f"No samples matched --tier {args.tier} --status {args.status}.")
        return

    eval_root = manifest_path.parent
    state = AnnotatorState(rows, active, eval_root=eval_root, resume=not args.no_resume)

    cv2.namedWindow(WINDOW_NAME, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(WINDOW_NAME, CANVAS_W, CANVAS_H)
    cv2.setMouseCallback(WINDOW_NAME, make_mouse_callback(state))

    while True:
        canvas = render_annotation_canvas(state)
        cv2.imshow(WINDOW_NAME, canvas)
        key = cv2.waitKey(30)
        if key == -1:
            continue
        if not handle_key(state, key):
            break
        if cv2.getWindowProperty(WINDOW_NAME, cv2.WND_PROP_VISIBLE) < 1:
            state.save()
            break

    cv2.destroyAllWindows()
    verified_total = sum(1 for r in state.rows if r["verification_status"] == "verified")
    print(f"Progress saved. Total verified: {verified_total}/{len(state.rows)}")


if __name__ == "__main__":
    main()
