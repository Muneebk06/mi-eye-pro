"""Standalone video demo for Member 3 Teacher Board & Movement Tracking."""

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np
import torch
from ultralytics import YOLO

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.member_3.teacher_tracking import TeacherBoardTracker, TeacherTrackingConfig  # noqa: E402

DEFAULT_VIDEO = REPO_ROOT / "dataset" / "teacher_videos" / "train" / "03_board_naseer.mp4"
DEFAULT_CONFIG = (
    REPO_ROOT / "dataset" / "member_3" / "teacher_tracking" / "calibration" / "03_board_naseer_zones.json"
)
DEFAULT_OUT_DIR = REPO_ROOT / "backend" / "member_3" / "reports" / "demo_outputs"


def resolve_path(raw: str) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else (REPO_ROOT / p)


def resolve_device(requested: str) -> str:
    if requested != "auto":
        return requested
    return "0" if torch.cuda.is_available() else "cpu"


def auto_select_teacher_track(
    tracks: Sequence[Tuple[int, np.ndarray, Optional[np.ndarray]]],
    tracker: TeacherBoardTracker,
    frame: np.ndarray,
) -> Optional[int]:
    """Select the most likely teacher track inside podium/whiteboard zones, or largest person."""
    if not tracks:
        return None
    best_score = -1.0
    best_id: Optional[int] = None
    for tid, bbox, pose in tracks:
        pos, _ = tracker.zone_detector.get_position(pose, bbox)
        zone = tracker.zone_detector.detect_zone(pos, frame)
        area = float(max(1.0, (bbox[2] - bbox[0]) * (bbox[3] - bbox[1])))
        zone_bonus = 2.0 if zone in ("whiteboard_area", "podium_area") else (0.5 if zone == "other" else 0.0)
        score = zone_bonus * 1e6 + area
        if score > best_score:
            best_score = score
            best_id = int(tid)
    return best_id


def draw_teacher_hud(frame: np.ndarray, data: Dict[str, Any], proc_fps: float) -> np.ndarray:
    """Draw compact activity HUD overlay without obscuring classroom board/zones."""
    durations = data["zone_durations"]
    lines = [
        f"Teacher ID: {data['person_id']} | Pos: {data['position_source']}",
        f"Zone: {data['current_zone']} | Time: {data['timestamp']:.1f}s | FPS: {proc_fps:.1f}",
        f"Board: {data['board_status']} ({data['board_usage']})",
        f"Whiteboard: {durations['whiteboard_area']:.1f}s ({data['zone_percentages']['whiteboard_area']:.1f}%)",
        f"Podium: {durations['podium_area']:.1f}s ({data['zone_percentages']['podium_area']:.1f}%)",
        f"Students: {durations['student_area']:.1f}s | Other: {durations['other']:.1f}s | Unk: {durations['unknown']:.1f}s",
    ]

    overlay = frame.copy()
    cv2.rectangle(overlay, (10, 10), (590, 195), (15, 15, 15), -1)
    frame = cv2.addWeighted(overlay, 0.65, frame, 0.35, 0)

    for idx, text in enumerate(lines):
        color = (255, 255, 255)
        if idx == 2:
            color = (0, 255, 0) if data["board_usage"] is True else ((0, 255, 255) if data["board_usage"] is None else (210, 210, 210))
        cv2.putText(frame, text, (20, 35 + idx * 27), cv2.FONT_HERSHEY_SIMPLEX, 0.58, color, 2)
    return frame


def run_teacher_demo(
    video_path: Path,
    config_path: Path,
    output_video: Optional[Path],
    output_json: Optional[Path],
    headless: bool = False,
    auto_select: bool = False,
    max_frames: Optional[int] = None,
    stride: int = 1,
    device: str = "auto",
) -> Dict[str, Any]:
    """Run TeacherBoardTracker over a video and persist annotated MP4 + JSON session summary."""
    used_device = resolve_device(device)
    cfg = TeacherTrackingConfig(
        device=used_device,
        sample_stride=max(1, stride),
        max_frames=max_frames,
    )
    model = YOLO(str(cfg.model_path))
    tracker = TeacherBoardTracker(config_path, config=cfg)

    cap = cv2.VideoCapture(str(video_path), cv2.CAP_FFMPEG)
    if not cap.isOpened():
        raise RuntimeError(f"Unable to open teacher video: {video_path}")
    cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 1)

    fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
    total_video_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    print(
        f"[TeacherDemo] Running {video_path.name} (total={total_video_frames}, stride={cfg.sample_stride}, device={used_device})...",
        file=sys.stderr,
        flush=True,
    )
    writer: Optional[cv2.VideoWriter] = None

    selected_id: Optional[int] = None
    person_boxes: List[Tuple[int, float, float, float, float]] = []
    scale_x = 1.0
    scale_y = 1.0

    def on_mouse(event: int, x: int, y: int, _flags: int, _param) -> None:
        nonlocal selected_id
        if event != cv2.EVENT_LBUTTONDOWN or selected_id is not None:
            return
        ix, iy = x / scale_x, y / scale_y
        matches = [
            ((x2 - x1) * (y2 - y1), pid)
            for pid, x1, y1, x2, y2 in person_boxes
            if x1 <= ix <= x2 and y1 <= iy <= y2
        ]
        if matches:
            selected_id = min(matches)[1]
            tracker.reset()

    window_name = "MEye-Pro Teacher Tracking Demo"
    if not headless:
        cv2.namedWindow(window_name, cv2.WINDOW_AUTOSIZE)
        cv2.setMouseCallback(window_name, on_mouse)

    frame_idx = 0
    processed_count = 0
    t_start = time.perf_counter()

    try:
        while True:
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            if frame_idx % cfg.sample_stride != 0:
                frame_idx += 1
                continue

            timestamp = frame_idx / fps
            frame_idx += 1
            processed_count += 1
            t0 = time.perf_counter()

            result = model.track(
                frame,
                persist=True,
                tracker=cfg.tracker_config,
                conf=cfg.person_conf,
                imgsz=cfg.imgsz,
                device=used_device,
                verbose=False,
            )[0]

            tracks: List[Tuple[int, np.ndarray, Optional[np.ndarray]]] = []
            person_boxes = []
            if result.boxes is not None and result.boxes.id is not None:
                boxes = result.boxes.xyxy.cpu().numpy()
                ids = result.boxes.id.int().cpu().tolist()
                kpts = result.keypoints.data.cpu().numpy() if result.keypoints is not None else None
                for i, tid in enumerate(ids):
                    p = kpts[i] if kpts is not None else None
                    tracks.append((tid, boxes[i], p))
                    person_boxes.append((tid, float(boxes[i][0]), float(boxes[i][1]), float(boxes[i][2]), float(boxes[i][3])))

            if selected_id is None and (auto_select or headless):
                selected_id = auto_select_teacher_track(tracks, tracker, frame)

            if selected_id is None and not headless:
                fh, fw = frame.shape[:2]
                disp_scale = min(1280.0 / fw, 720.0 / fh, 1.0)
                disp_size = (int(fw * disp_scale), int(fh * disp_scale))
                scale_x = disp_size[0] / fw
                scale_y = disp_size[1] / fh
                prompt_img = result.plot()
                cv2.putText(prompt_img, "Click on Teacher (or Q to quit)", (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 255, 255), 2)
                cv2.imshow(window_name, cv2.resize(prompt_img, disp_size))
                while selected_id is None and person_boxes:
                    k = cv2.waitKey(30) & 0xFF
                    if k in (ord("q"), ord("Q")):
                        return {}
                if selected_id is None:
                    continue

            matched_tid, matched_bbox, matched_pose = tracker.match_teacher_track(tracks, frame.shape, timestamp)
            if matched_tid is not None:
                selected_id = matched_tid
            data = tracker.update(selected_id, matched_bbox, matched_pose, frame, timestamp)

            annotated = tracker.draw_zones(frame.copy())
            if matched_bbox is not None:
                bx1, by1, bx2, by2 = map(int, matched_bbox[:4])
                cv2.rectangle(annotated, (bx1, by1), (bx2, by2), (0, 255, 0), 2)
            if data["position"] is not None:
                pt_color = (0, 255, 0) if data["position_source"] == "shoulder_midpoint" else (0, 255, 255)
                cv2.circle(annotated, data["position"], 9, pt_color, -1)

            proc_fps = 1.0 / max(1e-6, time.perf_counter() - t0)
            if processed_count == 1 or processed_count % 50 == 0:
                print(
                    f"[TeacherDemo] frame {processed_count} | t={timestamp:.1f}s | zone={data['current_zone']} | board={data['board_usage']} | {proc_fps:.1f} FPS",
                    file=sys.stderr,
                    flush=True,
                )
            annotated = draw_teacher_hud(annotated, data, proc_fps)

            if writer is None and output_video is not None:
                fh, fw = annotated.shape[:2]
                output_video.parent.mkdir(parents=True, exist_ok=True)
                fourcc = cv2.VideoWriter_fourcc(*"mp4v")
                writer = cv2.VideoWriter(str(output_video), fourcc, max(1.0, fps / cfg.sample_stride), (fw, fh))
            if writer is not None:
                writer.write(annotated)

            if not headless:
                fh, fw = annotated.shape[:2]
                disp_scale = min(1280.0 / fw, 720.0 / fh, 1.0)
                disp_size = (int(fw * disp_scale), int(fh * disp_scale))
                scale_x = disp_size[0] / fw
                scale_y = disp_size[1] / fh
                cv2.imshow(window_name, cv2.resize(annotated, disp_size))
                key = cv2.waitKey(1) & 0xFF
                if key in (ord("r"), ord("R")):
                    selected_id = None
                    tracker.reset()
                elif key in (ord("q"), ord("Q")):
                    break

            if max_frames is not None and processed_count >= max_frames:
                break
    finally:
        cap.release()
        if writer is not None:
            writer.release()
        if not headless:
            cv2.destroyAllWindows()

    wall_sec = max(1e-6, time.perf_counter() - t_start)
    summary = tracker.get_summary()
    summary.update(
        {
            "module": "teacher_tracking",
            "video": video_path.resolve().relative_to(REPO_ROOT.resolve()).as_posix() if video_path.resolve().is_relative_to(REPO_ROOT.resolve()) else str(video_path),
            "device": used_device,
            "frames_processed": processed_count,
            "avg_fps": round(processed_count / wall_sec, 2),
            "output_video": str(output_video) if output_video else None,
        }
    )

    if output_json is not None:
        output_json.parent.mkdir(parents=True, exist_ok=True)
        output_json.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    return summary


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Standalone Teacher Board & Movement Tracking Demo.")
    parser.add_argument("--video", default=str(DEFAULT_VIDEO), help="Classroom video path.")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="Calibrated zones JSON path.")
    parser.add_argument("--output-video", default=str(DEFAULT_OUT_DIR / "teacher_demo.mp4"))
    parser.add_argument("--output-json", default=str(DEFAULT_OUT_DIR / "teacher_demo_summary.json"))
    parser.add_argument("--headless", action="store_true", help="Run without OpenCV GUI window.")
    parser.add_argument("--auto-select", action="store_true", help="Auto-select teacher track without mouse click.")
    parser.add_argument("--max-frames", type=int, default=None, help="Optional limit for quick smoke tests.")
    parser.add_argument("--stride", type=int, default=1, help="Process every Nth frame.")
    parser.add_argument("--device", default="auto", help="Device ('auto', '0', 'cpu').")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    summary = run_teacher_demo(
        video_path=resolve_path(args.video),
        config_path=resolve_path(args.config),
        output_video=resolve_path(args.output_video) if args.output_video else None,
        output_json=resolve_path(args.output_json) if args.output_json else None,
        headless=args.headless,
        auto_select=args.auto_select,
        max_frames=args.max_frames,
        stride=args.stride,
        device=args.device,
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
