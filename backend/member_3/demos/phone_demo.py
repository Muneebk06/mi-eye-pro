"""Standalone video demo for Member 3 Student Phone Usage Detection."""

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
import torch
from ultralytics import YOLO

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.member_3.phone_detection import PhoneDetectionConfig, PhoneUsageDetector  # noqa: E402
from backend.member_3.phone_detection.phone_detector import resolve_device  # noqa: E402

DEFAULT_VIDEO = REPO_ROOT / "dataset" / "student_videos" / "train" / "03_front_IMG_7404.mov"
DEFAULT_OUT_DIR = REPO_ROOT / "backend" / "member_3" / "reports" / "demo_outputs"

STATUS_COLORS = {
    "confirmed": (0, 0, 255),
    "candidate": (0, 220, 255),
    "uncertain": (255, 160, 0),
    "idle": (180, 120, 60),
}


def resolve_path(raw: str) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else (REPO_ROOT / p)


def run_phone_demo(
    video_path: Path,
    output_video: Optional[Path],
    output_json: Optional[Path],
    headless: bool = False,
    max_frames: Optional[int] = None,
    stride: int = 1,
    conf: float = 0.25,
    imgsz: int = 1280,
    filter_mode: str = "hybrid",
    device: str = "auto",
) -> Dict[str, Any]:
    """Run standalone PhoneUsageDetector on video, saving annotated MP4 + JSON event report."""
    used_device = resolve_device(device)
    cfg = PhoneDetectionConfig(
        device=used_device,
        phone_conf=conf,
        imgsz=imgsz,
        filter_mode=filter_mode,
    )
    pose_model = YOLO(str(cfg.pose_model_path))
    usage_tracker = PhoneUsageDetector(config=cfg)

    cap = cv2.VideoCapture(str(video_path), cv2.CAP_FFMPEG)
    if not cap.isOpened():
        raise RuntimeError(f"Unable to open student video: {video_path}")
    cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 1)

    fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
    total_video_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    print(
        f"[PhoneDemo] Running {video_path.name} (total={total_video_frames}, stride={max(1, stride)}, imgsz={imgsz}, device={used_device})...",
        file=sys.stderr,
        flush=True,
    )
    writer: Optional[cv2.VideoWriter] = None

    window_name = "MEye-Pro Phone Usage Detection Demo"
    if not headless:
        cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
        cv2.resizeWindow(window_name, 1280, 720)

    frame_idx = 0
    processed = 0
    confirmed_frames = 0
    candidate_frames = 0
    rejected_filter_count = 0
    max_confirmed_students = 0
    t_start = time.perf_counter()

    try:
        while True:
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            if frame_idx % max(1, stride) != 0:
                frame_idx += 1
                continue

            timestamp = frame_idx / fps
            frame_idx += 1
            processed += 1
            t0 = time.perf_counter()

            p_res = pose_model.track(
                frame,
                persist=True,
                tracker=cfg.tracker_config,
                conf=cfg.person_conf,
                imgsz=640,
                device=used_device,
                verbose=False,
            )[0]

            students: List[Tuple[int, np.ndarray, Optional[np.ndarray]]] = []
            if p_res.boxes is not None and len(p_res.boxes) > 0:
                boxes = p_res.boxes.xyxy.cpu().numpy()
                ids = (
                    p_res.boxes.id.int().cpu().tolist()
                    if p_res.boxes.id is not None
                    else list(range(len(boxes)))
                )
                kpts = p_res.keypoints.data.cpu().numpy() if p_res.keypoints is not None else None
                for i, tid in enumerate(ids):
                    pose = kpts[i] if kpts is not None else None
                    students.append((int(tid), boxes[i], pose))

            outputs, raw_phones = usage_tracker.update_batch(students, frame, timestamp)
            rejected_filter_count += sum(1 for c in raw_phones if not c.filter_passed)

            annotated = frame.copy()
            # Draw raw physical phone detections (green if filter passed, grey if rejected false positive).
            for cand in raw_phones:
                px1, py1, px2, py2 = cand.bbox
                c_color = (0, 255, 0) if cand.filter_passed else (130, 130, 130)
                cv2.rectangle(annotated, (px1, py1), (px2, py2), c_color, 2)
                tag = f"phone {cand.conf:.2f}" if cand.filter_passed else f"rej:{cand.verifier_label}"
                cv2.putText(annotated, tag, (px1, max(18, py1 - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.48, c_color, 1)

            # Draw student states.
            out_by_id = {o["person_id"]: o for o in outputs}
            confirmed_now = 0
            candidate_now = 0
            for tid, sbox, _ in students:
                out = out_by_id.get(tid)
                if out is None:
                    continue
                status = out["status"]
                if status == "confirmed":
                    confirmed_now += 1
                elif status == "candidate":
                    candidate_now += 1

                if status == "idle":
                    continue
                sx1, sy1, sx2, sy2 = map(int, sbox[:4])
                col = STATUS_COLORS.get(status, (200, 200, 200))
                cv2.rectangle(annotated, (sx1, sy1), (sx2, sy2), col, 2)
                lbl = f"ID {tid}: {status.upper()} ({out['confidence']:.2f})"
                cv2.putText(annotated, lbl, (sx1, max(20, sy1 - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.55, col, 2)

            if confirmed_now > 0:
                confirmed_frames += 1
            if candidate_now > 0:
                candidate_frames += 1
            max_confirmed_students = max(max_confirmed_students, confirmed_now)

            proc_fps = 1.0 / max(1e-6, time.perf_counter() - t0)
            if processed == 1 or processed % 25 == 0:
                print(
                    f"[PhoneDemo] frame {processed} | t={timestamp:.1f}s | confirmed={confirmed_now} | events={len(usage_tracker.get_all_events())} | {proc_fps:.1f} FPS",
                    file=sys.stderr,
                    flush=True,
                )
            hud = [
                f"Time: {timestamp:.1f}s | FPS: {proc_fps:.1f} | Students: {len(students)}",
                f"Phone Candidates: {sum(1 for c in raw_phones if c.filter_passed)} pass / {sum(1 for c in raw_phones if not c.filter_passed)} filtered",
                f"Confirmed Use Now: {confirmed_now} | Total Events: {len(usage_tracker.get_all_events())}",
            ]
            overlay = annotated.copy()
            cv2.rectangle(overlay, (10, 10), (540, 112), (15, 15, 15), -1)
            annotated = cv2.addWeighted(overlay, 0.65, annotated, 0.35, 0)
            for idx, line in enumerate(hud):
                cv2.putText(annotated, line, (20, 35 + idx * 27), cv2.FONT_HERSHEY_SIMPLEX, 0.58, (255, 255, 255), 2)

            if writer is None and output_video is not None:
                fh, fw = annotated.shape[:2]
                output_video.parent.mkdir(parents=True, exist_ok=True)
                fourcc = cv2.VideoWriter_fourcc(*"mp4v")
                writer = cv2.VideoWriter(str(output_video), fourcc, max(1.0, fps / max(1, stride)), (fw, fh))
            if writer is not None:
                writer.write(annotated)

            if not headless:
                fh, fw = annotated.shape[:2]
                disp_scale = min(1280.0 / fw, 720.0 / fh, 1.0)
                cv2.imshow(window_name, cv2.resize(annotated, (int(fw * disp_scale), int(fh * disp_scale))))
                if (cv2.waitKey(1) & 0xFF) in (ord("q"), ord("Q")):
                    break

            if max_frames is not None and processed >= max_frames:
                break
    finally:
        cap.release()
        if writer is not None:
            writer.release()
        if not headless:
            cv2.destroyAllWindows()

    wall_sec = max(1e-6, time.perf_counter() - t_start)
    events = usage_tracker.get_all_events()
    summary = {
        "module": "phone_detection",
        "video": video_path.resolve().relative_to(REPO_ROOT.resolve()).as_posix() if video_path.resolve().is_relative_to(REPO_ROOT.resolve()) else str(video_path),
        "model": cfg.yolo_model_path.name,
        "pose_model": cfg.pose_model_path.name,
        "imgsz": cfg.imgsz,
        "conf": cfg.phone_conf,
        "filter_mode": cfg.filter_mode,
        "device": used_device,
        "frames_processed": processed,
        "avg_fps": round(processed / wall_sec, 2),
        "frames_with_confirmed_phone_use": confirmed_frames,
        "frames_with_candidate_phone": candidate_frames,
        "filtered_false_positive_candidates": rejected_filter_count,
        "max_concurrent_confirmed_students": max_confirmed_students,
        "event_count": len(events),
        "events": events,
        "output_video": str(output_video) if output_video else None,
    }

    if output_json is not None:
        output_json.parent.mkdir(parents=True, exist_ok=True)
        output_json.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    return summary


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Standalone Student Phone Usage Detection Demo.")
    parser.add_argument("--video", default=str(DEFAULT_VIDEO), help="Classroom student video path.")
    parser.add_argument("--output-video", default=str(DEFAULT_OUT_DIR / "phone_demo.mp4"))
    parser.add_argument("--output-json", default=str(DEFAULT_OUT_DIR / "phone_demo_events.json"))
    parser.add_argument("--headless", action="store_true", help="Run without OpenCV GUI window.")
    parser.add_argument("--max-frames", type=int, default=None, help="Optional frame cap for quick smoke test.")
    parser.add_argument("--stride", type=int, default=1, help="Process every Nth frame.")
    parser.add_argument("--conf", type=float, default=0.25, help="YOLO phone confidence threshold.")
    parser.add_argument("--imgsz", type=int, default=1280, help="YOLO phone inference resolution.")
    parser.add_argument("--filter-mode", choices=["hybrid", "mobilenet", "geometry", "none"], default="hybrid")
    parser.add_argument("--device", default="auto", help="Device ('auto', '0', 'cpu').")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    summary = run_phone_demo(
        video_path=resolve_path(args.video),
        output_video=resolve_path(args.output_video) if args.output_video else None,
        output_json=resolve_path(args.output_json) if args.output_json else None,
        headless=args.headless,
        max_frames=args.max_frames,
        stride=args.stride,
        conf=args.conf,
        imgsz=args.imgsz,
        filter_mode=args.filter_mode,
        device=args.device,
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
