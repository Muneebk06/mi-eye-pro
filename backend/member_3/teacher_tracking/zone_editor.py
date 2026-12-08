"""Interactive OpenCV classroom zone calibration editor for Teacher Tracking."""

import argparse
import json
import shutil
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_VIDEO = ROOT / "dataset" / "teacher_videos" / "test" / "test_03_board_podium_IMG_7410.mov"
DEFAULT_SAVE_DIR = ROOT / "dataset" / "member_3" / "teacher_tracking" / "calibration"

ZONE_NAMES: Tuple[str, ...] = (
    "board_surface",
    "whiteboard_area",
    "podium_area",
    "student_area",
)

ZONE_COLORS: Dict[str, Tuple[int, int, int]] = {
    "board_surface": (255, 0, 180),
    "whiteboard_area": (0, 255, 0),
    "podium_area": (255, 100, 0),
    "student_area": (0, 180, 255),
}


def load_reference_frame(video_path: Path, timestamp_sec: float = 0.0) -> Tuple[np.ndarray, int, int]:
    """Read an EXIF-oriented calibration frame from `video_path`."""
    cap = cv2.VideoCapture(str(video_path), cv2.CAP_FFMPEG)
    if not cap.isOpened():
        raise RuntimeError(f"Unable to open video: {video_path}")
    try:
        cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 1)
        if timestamp_sec > 0.0:
            cap.set(cv2.CAP_PROP_POS_MSEC, float(timestamp_sec) * 1000.0)
        ok, frame = cap.read()
        if not ok or frame is None:
            raise RuntimeError(f"Unable to read reference frame from {video_path}")
        orig_h, orig_w = frame.shape[:2]
        return frame, orig_w, orig_h
    finally:
        cap.release()


def save_zone_config(
    save_path: Path,
    video_path: Path,
    zones: Dict[str, List[Tuple[int, int]]],
    disp_w: int,
    disp_h: int,
    orig_w: int,
    orig_h: int,
    timestamp_sec: float = 0.0,
) -> Path:
    """Save normalized classroom zones JSON, backing up any existing file first."""
    save_path.parent.mkdir(parents=True, exist_ok=True)
    if save_path.is_file():
        bak_path = save_path.with_suffix(".json.bak")
        shutil.copy2(save_path, bak_path)

    normalized_zones = {
        name: [[round(x / disp_w, 6), round(y / disp_h, 6)] for x, y in polygon]
        for name, polygon in zones.items()
    }
    rel_src = video_path.resolve().relative_to(ROOT.resolve()).as_posix() if video_path.resolve().is_relative_to(ROOT.resolve()) else video_path.as_posix()
    config = {
        "camera_id": video_path.stem,
        "source_video": rel_src,
        "reference_timestamp": float(timestamp_sec),
        "frame_width": int(orig_w),
        "frame_height": int(orig_h),
        "zone_priority": ["podium_area", "whiteboard_area", "student_area"],
        "zones": normalized_zones,
    }
    with save_path.open("w", encoding="utf-8") as handle:
        json.dump(config, handle, indent=4)
    return save_path


def run_editor(video_path: Path, save_path: Path, timestamp_sec: float = 0.0) -> None:
    """Launch OpenCV interactive polygon editor."""
    raw_frame, orig_w, orig_h = load_reference_frame(video_path, timestamp_sec=timestamp_sec)
    scale = min(1280.0 / orig_w, 720.0 / orig_h, 1.0)
    disp_w, disp_h = int(orig_w * scale), int(orig_h * scale)
    frame = cv2.resize(raw_frame, (disp_w, disp_h))

    zones: Dict[str, List[Tuple[int, int]]] = {}
    points: List[Tuple[int, int]] = []
    active_zone = ZONE_NAMES[0]

    def mouse_callback(event: int, x: int, y: int, _flags: int, _param) -> None:
        if event == cv2.EVENT_LBUTTONDOWN:
            points.append((x, y))
        elif event == cv2.EVENT_RBUTTONDOWN and points:
            points.pop()

    window_name = "Classroom Zone Editor"
    cv2.namedWindow(window_name, cv2.WINDOW_AUTOSIZE)
    cv2.setMouseCallback(window_name, mouse_callback)

    print("1-Board Surface | 2-Whiteboard Area | 3-Podium Area | 4-Student Area")
    print("Left Click-Add | Right Click-Undo | Enter-Complete | R-Reset | S-Save | Q-Quit")

    while True:
        display = frame.copy()
        overlay = frame.copy()

        for name, polygon in zones.items():
            pts_arr = np.array(polygon, dtype=np.int32)
            cv2.fillPoly(overlay, [pts_arr], ZONE_COLORS[name])

        display = cv2.addWeighted(overlay, 0.25, display, 0.75, 0)

        for name, polygon in zones.items():
            pts_arr = np.array(polygon, dtype=np.int32)
            cv2.polylines(display, [pts_arr], True, ZONE_COLORS[name], 2)
            x, y = polygon[0]
            cv2.putText(display, name, (x, max(y - 8, 20)), cv2.FONT_HERSHEY_SIMPLEX, 0.6, ZONE_COLORS[name], 2)

        for pt in points:
            cv2.circle(display, pt, 5, ZONE_COLORS[active_zone], -1)
        if len(points) > 1:
            cv2.polylines(display, [np.array(points, dtype=np.int32)], False, ZONE_COLORS[active_zone], 2)

        cv2.putText(display, f"Active Zone: {active_zone}", (15, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
        cv2.imshow(window_name, display)
        key = cv2.waitKey(20) & 0xFF

        if key in (ord("1"), ord("2"), ord("3"), ord("4")):
            active_zone = ZONE_NAMES[key - ord("1")]
            points = []
        elif key in (13, 10):
            if len(points) >= 3 and cv2.contourArea(np.array(points, dtype=np.int32)) > 0:
                zones[active_zone] = points.copy()
                points = []
                print("Zone completed:", active_zone)
            else:
                print("At least 3 non-collinear points required")
        elif key in (ord("r"), ord("R")):
            points = []
            zones.pop(active_zone, None)
        elif key in (ord("s"), ord("S")):
            if not zones:
                print("No completed zones to save")
                continue
            saved = save_zone_config(save_path, video_path, zones, disp_w, disp_h, orig_w, orig_h, timestamp_sec)
            print("Configuration saved:", saved)
        elif key in (ord("q"), ord("Q")):
            break

    cv2.destroyAllWindows()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Interactive OpenCV teacher classroom zone editor.")
    parser.add_argument("--video", default=str(DEFAULT_VIDEO), help="Path to reference classroom video.")
    parser.add_argument("--output", default=None, help="Output JSON calibration path (defaults to <video_stem>_zones.json).")
    parser.add_argument("--timestamp", type=float, default=0.0, help="Reference frame timestamp in seconds.")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    vid = Path(args.video)
    out = Path(args.output) if args.output else (DEFAULT_SAVE_DIR / f"{vid.stem}_zones.json")
    run_editor(vid, out, timestamp_sec=args.timestamp)
