"""Unified YOLO11 Activity Engine wired to MEyeProDB.

Combines:
1. Single-pass `models/yolo11n-pose.pt` + Nehal's `botsort_custom.yaml` (person tracking + COCO-17 pose)
2. Member 3 `PhoneUsageDetector` (`models/yolo11m.pt` + pose wrist/head association + temporal filter)
3. `SittingClassifier` (COCO-17 upright sitting vs. slouching/head-down/standing, zero extra neural net)
4. Member 3 `TeacherBoardTracker` (calibrated or default polygon zones + whiteboard interaction)
"""
from __future__ import annotations

import json
import logging
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import cv2
import numpy as np
from sqlalchemy import text
from ultralytics import YOLO

from backend.api.db import db_session
from backend.member_3.phone_detection.config import PhoneDetectionConfig
from backend.member_3.phone_detection.phone_detector import PhoneDetector
from backend.member_3.phone_detection.phone_usage_tracker import PhoneUsageDetector
from backend.member_3.teacher_tracking.config import TeacherTrackingConfig
from backend.member_3.teacher_tracking.teacher_board_tracker import TeacherBoardTracker

from .face_engine import IdentityClassifier, _load_enrolled_identities, get_face_engine
from .sitting_classifier import SittingClassifier
from .video_source import VideoSource, get_runtime_profile

logger = logging.getLogger("backend.cv.activity_engine")

REPO_ROOT = Path(__file__).resolve().parents[2]
MODELS_DIR = REPO_ROOT / "models"
POSE_WEIGHTS = MODELS_DIR / "yolo11n-pose.pt"
PHONE_WEIGHTS = MODELS_DIR / "yolo11m.pt"

STORAGE_DIR = REPO_ROOT / "backend" / "storage"
SNAPSHOTS_DIR = STORAGE_DIR / "snapshots"
OUTPUTS_DIR = STORAGE_DIR / "outputs"

DEFAULT_ZONE_CONFIG: Dict[str, Any] = {
    "zone_priority": ["podium_area", "whiteboard_area", "student_area"],
    "zones": {
        "board_surface": [[0.15, 0.05], [0.85, 0.05], [0.85, 0.48], [0.15, 0.48]],
        "whiteboard_area": [[0.12, 0.05], [0.88, 0.05], [0.88, 0.62], [0.12, 0.62]],
        "podium_area": [[0.02, 0.20], [0.28, 0.20], [0.28, 0.78], [0.02, 0.78]],
        "student_area": [[0.05, 0.58], [0.95, 0.58], [0.95, 0.98], [0.05, 0.98]],
    },
}


class _SharedModels:
    """Lazy thread-safe cache for heavy pretrained YOLO11 phone detector weights."""

    _lock = threading.Lock()
    _phone_detector: Optional[PhoneDetector] = None

    @classmethod
    def get_phone_detector(cls) -> PhoneDetector:
        if cls._phone_detector is None:
            with cls._lock:
                if cls._phone_detector is None:
                    profile = get_runtime_profile()
                    cfg = PhoneDetectionConfig(
                        yolo_model_path=PHONE_WEIGHTS,
                        pose_model_path=POSE_WEIGHTS,
                        tracker_config=profile.tracker_config,
                        device=profile.device,
                        use_half=profile.use_fp16,
                        imgsz=profile.phone_imgsz,
                        filter_mode="geometry",  # deterministic offline filter (never triggers torchvision download)
                    )
                    cls._phone_detector = PhoneDetector(config=cfg, model_path=PHONE_WEIGHTS)
                    logger.info(
                        "Loaded YOLO11m PhoneDetector on device=%s (imgsz=%d, fp16=%s)",
                        profile.device,
                        profile.phone_imgsz,
                        profile.use_fp16,
                    )
        return cls._phone_detector


def _extract_pose_tracks(result: Any) -> List[Tuple[int, List[float], Optional[np.ndarray]]]:
    """Convert an Ultralytics pose tracking result into `[(track_id, [x1,y1,x2,y2], keypoints_17x3), ...]`."""
    if result is None or result.boxes is None or len(result.boxes) == 0:
        return []

    xyxy = result.boxes.xyxy.cpu().numpy()
    if result.boxes.id is not None:
        ids = result.boxes.id.int().cpu().numpy().tolist()
    else:
        ids = list(range(1, len(xyxy) + 1))

    kps_all: Optional[np.ndarray] = None
    if getattr(result, "keypoints", None) is not None and result.keypoints is not None and result.keypoints.data is not None:
        kps_data = result.keypoints.data
        if len(kps_data) == len(xyxy):
            kps_all = kps_data.cpu().numpy()

    tracks: List[Tuple[int, List[float], Optional[np.ndarray]]] = []
    for idx, (tid, box) in enumerate(zip(ids, xyxy)):
        pose = kps_all[idx] if kps_all is not None else None
        tracks.append((int(tid), [float(box[0]), float(box[1]), float(box[2]), float(box[3])], pose))
    return tracks


def _resolve_camera_for_session(
    session_id: int,
    camera_id: Optional[int],
    prefer_position: str = "Front",
) -> Tuple[int, Optional[int], Optional[str]]:
    """Return `(section_id, resolved_camera_id, zone_polygons_json)` for `session_id`."""
    with db_session() as db:
        sess = db.execute(
            text("SELECT session_id, section_id, venue_id FROM dbo.lecture_sessions WHERE session_id = :sid"),
            {"sid": int(session_id)},
        ).mappings().first()
        if sess is None:
            raise ValueError(f"Lecture session {session_id} not found")

        section_id = int(sess["section_id"])
        venue_id = int(sess["venue_id"])
        if camera_id is not None:
            cam = db.execute(
                text("SELECT camera_id, zone_polygons_json FROM dbo.cameras WHERE camera_id = :cid"),
                {"cid": int(camera_id)},
            ).mappings().first()
            if cam:
                return section_id, int(cam["camera_id"]), cam["zone_polygons_json"]
            return section_id, int(camera_id), None

        cam = db.execute(
            text(
                "SELECT TOP 1 camera_id, zone_polygons_json FROM dbo.cameras "
                "WHERE venue_id = :vid AND is_active = 1 "
                "ORDER BY CASE WHEN LOWER(position) = :pref THEN 0 ELSE 1 END, camera_id"
            ),
            {"vid": venue_id, "pref": prefer_position.lower()},
        ).mappings().first()
        if cam:
            return section_id, int(cam["camera_id"]), cam["zone_polygons_json"]
        return section_id, None, None


def _try_identify_student_in_crop(
    frame: np.ndarray,
    person_bbox: Sequence[float],
    classifier: Optional[IdentityClassifier],
) -> Optional[int]:
    if classifier is None or not classifier.identities:
        return None
    fh, fw = frame.shape[:2]
    x1, y1, x2, y2 = (int(person_bbox[0]), int(person_bbox[1]), int(person_bbox[2]), int(person_bbox[3]))
    pad_x = max(16, int(0.15 * (x2 - x1)))
    pad_y = max(16, int(0.15 * (y2 - y1)))
    cx1 = max(0, x1 - pad_x)
    cy1 = max(0, y1 - pad_y)
    cx2 = min(fw, x2 + pad_x)
    cy2 = min(fh, y2 + pad_y)
    crop = frame[cy1:cy2, cx1:cx2]
    if crop.size == 0:
        return None
    faces = get_face_engine().detect_faces(crop)
    if not faces:
        return None
    largest = max(faces, key=lambda f: float((f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1])))
    matched, _ = classifier.predict(largest.normed_embedding)
    return matched.user_id if matched is not None else None


# --------------------------------------------------------------------------- #
# 1. Student Activity (Phone Usage + Pose Sitting)
# --------------------------------------------------------------------------- #
def run_student_activity(
    session_id: int,
    video_source: Union[str, int, Path],
    camera_id: Optional[int] = None,
    sample_fps: Optional[float] = None,
    max_live_duration_sec: float = 30.0,
) -> Dict[str, Any]:
    """Run single-pass `yolo11n-pose` + `PhoneUsageDetector` + `SittingClassifier` and update MEyeProDB."""
    if not POSE_WEIGHTS.is_file():
        raise FileNotFoundError(f"Pose model weights not found: {POSE_WEIGHTS}")

    section_id, resolved_cam_id, _ = _resolve_camera_for_session(session_id, camera_id, prefer_position="Front")
    profile = get_runtime_profile()
    eff_fps = float(sample_fps if sample_fps is not None else profile.sample_fps)

    # Optional face classifier to attribute phone alerts to an enrolled student when visible
    face_classifier: Optional[IdentityClassifier] = None
    with db_session() as db:
        enrolled = _load_enrolled_identities(db, role="student", section_id=section_id)
        if enrolled:
            face_classifier = IdentityClassifier()
            face_classifier.fit(enrolled)

    # Fresh pose model instance per run keeps BoT-SORT Kalman state isolated across concurrent/sequential jobs
    pose_model = YOLO(str(POSE_WEIGHTS))
    shared_phone_det = _SharedModels.get_phone_detector()
    phone_cfg = PhoneDetectionConfig(
        yolo_model_path=PHONE_WEIGHTS,
        pose_model_path=POSE_WEIGHTS,
        tracker_config=profile.tracker_config,
        device=profile.device,
        use_half=profile.use_fp16,
        imgsz=profile.phone_imgsz,
        filter_mode="geometry",
        min_confirm_frames=2,
        min_confirm_duration_sec=0.25,
    )
    phone_tracker = PhoneUsageDetector(config=phone_cfg, detector=shared_phone_det)
    sitting_classifier = SittingClassifier()

    SNAPSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    confirmed_phone_tracks: Dict[int, Dict[str, Any]] = {}
    frames_processed = 0

    with VideoSource(video_source, sample_fps=eff_fps) as vs:
        max_dur = max_live_duration_sec if vs.is_live else None
        for _, ts_sec, frame in vs.frames(sample_fps=eff_fps, max_duration_sec=max_dur):
            frames_processed += 1
            pose_res = pose_model.track(
                frame,
                persist=True,
                tracker=profile.tracker_config,
                classes=[0],
                conf=0.25,
                imgsz=profile.pose_imgsz,
                device=profile.device,
                half=profile.use_fp16 and profile.device != "cpu",
                verbose=False,
            )[0]

            tracks = _extract_pose_tracks(pose_res)
            sitting_classifier.update_batch(tracks)
            phone_outputs, _ = phone_tracker.update_batch(tracks, frame, ts_sec)

            track_box_map = {tid: bbox for tid, bbox, _ in tracks}
            for out in phone_outputs:
                tid = int(out["person_id"])
                if not out["phone_usage"]:
                    continue
                if tid in confirmed_phone_tracks:
                    if out["confidence"] > confirmed_phone_tracks[tid]["confidence"]:
                        confirmed_phone_tracks[tid]["confidence"] = out["confidence"]
                    continue

                pbox = track_box_map.get(tid)
                ann = frame.copy()
                if pbox is not None:
                    x1, y1, x2, y2 = (int(v) for v in pbox)
                    cv2.rectangle(ann, (x1, y1), (x2, y2), (0, 140, 255), 2)
                    cv2.putText(
                        ann,
                        f"Mobile Usage #{tid} ({out['confidence']*100:.0f}%)",
                        (x1, max(20, y1 - 8)),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.55,
                        (0, 140, 255),
                        2,
                    )
                if out["matched_phone_bbox"]:
                    px1, py1, px2, py2 = (int(v) for v in out["matched_phone_bbox"])
                    cv2.rectangle(ann, (px1, py1), (px2, py2), (0, 0, 255), 2)

                fname = f"mobile_s{int(session_id)}_t{tid}_{uuid.uuid4().hex[:6]}.jpg"
                rel_snap = f"snapshots/{fname}"
                cv2.imwrite(str(STORAGE_DIR / rel_snap), ann)

                matched_uid = _try_identify_student_in_crop(frame, pbox, face_classifier) if pbox is not None else None
                confirmed_phone_tracks[tid] = {
                    "track_id": tid,
                    "student_id": matched_uid,
                    "timestamp_sec": round(float(ts_sec), 2),
                    "confidence": float(out["confidence"]),
                    "snapshot_path": rel_snap,
                }

    sitting_sum = sitting_classifier.summary()
    mobile_user_count = len(confirmed_phone_tracks)
    sitting_good_pct = float(sitting_sum["sitting_good_pct"])
    sitting_status = "ready" if frames_processed > 0 else "nodata"
    mobile_status = "ready" if frames_processed > 0 else "nodata"

    alerts_inserted = 0
    with db_session() as db:
        for hit in confirmed_phone_tracks.values():
            db.execute(
                text(
                    "INSERT INTO dbo.student_alerts "
                    "(event_type, student_id, session_id, camera_id, detected_at, confidence, snapshot_path, details, is_resolved) "
                    "VALUES ('mobile', :uid, :sid, :cid, :dt, :conf, :snap, :det, 0)"
                ),
                {
                    "uid": hit["student_id"],
                    "sid": int(session_id),
                    "cid": resolved_cam_id,
                    "dt": datetime.utcnow().replace(microsecond=0),
                    "conf": round(min(0.9999, max(0.0, hit["confidence"])), 4),
                    "snap": hit["snapshot_path"],
                    "det": f"Confirmed mobile phone usage at t={hit['timestamp_sec']}s (track #{hit['track_id']})",
                },
            )
            alerts_inserted += 1

        existing_raw = db.execute(
            text("SELECT activity_details_json FROM dbo.lecture_sessions WHERE session_id = :sid"),
            {"sid": int(session_id)},
        ).scalar_one_or_none()
        merged_details: Dict[str, Any] = {}
        if existing_raw:
            try:
                parsed = json.loads(existing_raw)
                if isinstance(parsed, dict):
                    merged_details = parsed
            except Exception:
                pass

        merged_details["student_activity"] = {
            "frames_processed": frames_processed,
            "sample_fps": eff_fps,
            "mobile_user_count": mobile_user_count,
            "phone_events": phone_tracker.get_all_events(),
            "sitting": sitting_sum,
        }

        db.execute(
            text(
                "UPDATE dbo.lecture_sessions "
                "SET mobile_status = :ms, mobile_user_count = :mc, "
                "sitting_status = :ss, sitting_good_pct = :sp, "
                "activity_details_json = :adj "
                "WHERE session_id = :sid"
            ),
            {
                "ms": mobile_status,
                "mc": mobile_user_count,
                "ss": sitting_status,
                "sp": sitting_good_pct,
                "adj": json.dumps(merged_details),
                "sid": int(session_id),
            },
        )

    return {
        "session_id": int(session_id),
        "frames_processed": frames_processed,
        "mobile_status": mobile_status,
        "mobile_user_count": mobile_user_count,
        "mobile_alerts_created": alerts_inserted,
        "sitting_status": sitting_status,
        "sitting_good_pct": sitting_good_pct,
        "sitting_breakdown": sitting_sum["breakdown"],
    }


# --------------------------------------------------------------------------- #
# 2. Teacher Zone & Whiteboard Tracking
# --------------------------------------------------------------------------- #
def _prepare_zone_config_file(session_id: int, zone_polygons_json: Optional[str]) -> Path:
    out_dir = OUTPUTS_DIR / f"session_{int(session_id)}"
    out_dir.mkdir(parents=True, exist_ok=True)
    cfg_file = out_dir / "zones_config.json"

    resolved = DEFAULT_ZONE_CONFIG
    if zone_polygons_json:
        try:
            parsed = json.loads(zone_polygons_json)
            if isinstance(parsed, dict):
                if "zones" in parsed and isinstance(parsed["zones"], dict):
                    resolved = parsed
                elif any(isinstance(v, list) for v in parsed.values()):
                    resolved = {"zone_priority": DEFAULT_ZONE_CONFIG["zone_priority"], "zones": parsed}
        except Exception as exc:
            logger.warning("Invalid camera zone_polygons_json for session %s (%s); using default zones.", session_id, exc)

    cfg_file.write_text(json.dumps(resolved, indent=2), encoding="utf-8")
    return cfg_file


def _select_initial_teacher_track(
    tracks: Sequence[Tuple[int, List[float], Optional[np.ndarray]]],
    frame_h: int,
) -> Tuple[Optional[int], Optional[List[float]], Optional[np.ndarray]]:
    """Pick the most prominent person standing in the front/upper teaching area on initial acquisition."""
    if not tracks:
        return None, None, None
    best = max(
        tracks,
        key=lambda item: (
            # Prefer tracks whose upper body is in the upper 75% of the frame, weighted by bounding-box area
            (1.5 if (0.5 * (item[1][1] + item[1][3])) <= 0.75 * frame_h else 1.0)
            * max(1.0, (item[1][2] - item[1][0]) * (item[1][3] - item[1][1]))
        ),
    )
    return best[0], best[1], best[2]


def run_teacher_tracking(
    session_id: int,
    video_source: Union[str, int, Path],
    camera_id: Optional[int] = None,
    sample_fps: Optional[float] = None,
    max_live_duration_sec: float = 30.0,
) -> Dict[str, Any]:
    """Run Member 3 `TeacherBoardTracker` on `video_source` and persist zone/board metrics to MEyeProDB."""
    if not POSE_WEIGHTS.is_file():
        raise FileNotFoundError(f"Pose model weights not found: {POSE_WEIGHTS}")

    _, resolved_cam_id, zone_polygons_json = _resolve_camera_for_session(session_id, camera_id, prefer_position="Back")
    cfg_path = _prepare_zone_config_file(session_id, zone_polygons_json)

    profile = get_runtime_profile()
    eff_fps = float(sample_fps if sample_fps is not None else profile.sample_fps)

    pose_model = YOLO(str(POSE_WEIGHTS))
    tracker = TeacherBoardTracker(
        config_path=cfg_path,
        config=TeacherTrackingConfig(pose_min_confidence=0.35, board_confirmation_time=0.5),
    )

    frames_processed = 0
    board_active_frames = 0

    with VideoSource(video_source, sample_fps=eff_fps) as vs:
        max_dur = max_live_duration_sec if vs.is_live else None
        for _, ts_sec, frame in vs.frames(sample_fps=eff_fps, max_duration_sec=max_dur):
            frames_processed += 1
            pose_res = pose_model.track(
                frame,
                persist=True,
                tracker=profile.tracker_config,
                classes=[0],
                conf=0.25,
                imgsz=profile.pose_imgsz,
                device=profile.device,
                half=profile.use_fp16 and profile.device != "cpu",
                verbose=False,
            )[0]

            tracks = _extract_pose_tracks(pose_res)
            if tracker.person_id is None:
                tid, bbox, pose = _select_initial_teacher_track(tracks, frame.shape[0])
            else:
                tid, bbox_seq, pose = tracker.match_teacher_track(tracks, frame.shape, ts_sec)
                bbox = list(bbox_seq) if bbox_seq is not None else None
                if bbox is None and tracks:
                    tid, bbox, pose = _select_initial_teacher_track(tracks, frame.shape[0])

            step_out = tracker.update(tid, bbox, pose, frame, ts_sec)
            if step_out["board_usage"] is True or step_out["raw_board_status"] == "possible_interaction":
                board_active_frames += 1

    summary = tracker.get_summary()
    raw_pcts: Dict[str, float] = {k: round(float(v), 2) for k, v in summary.get("percentages", {}).items()}
    board_frame_pct = round(100.0 * board_active_frames / frames_processed, 2) if frames_processed > 0 else 0.0
    whiteboard_zone_pct = float(raw_pcts.get("whiteboard_area", 0.0))
    board_usage_pct = round(max(board_frame_pct, whiteboard_zone_pct), 2)

    zones_payload: Dict[str, float] = {
        "whiteboard": whiteboard_zone_pct,
        "rostrum": float(raw_pcts.get("podium_area", 0.0)),
        "student_area": float(raw_pcts.get("student_area", 0.0)),
        "other": round(float(raw_pcts.get("other", 0.0)) + float(raw_pcts.get("unknown", 0.0)), 2),
        "board_interaction": board_frame_pct,
    }
    tracking_status = "ready" if frames_processed > 0 else "nodata"

    with db_session() as db:
        existing_raw = db.execute(
            text("SELECT activity_details_json FROM dbo.lecture_sessions WHERE session_id = :sid"),
            {"sid": int(session_id)},
        ).scalar_one_or_none()
        merged_details: Dict[str, Any] = {}
        if existing_raw:
            try:
                parsed = json.loads(existing_raw)
                if isinstance(parsed, dict):
                    merged_details = parsed
            except Exception:
                pass

        merged_details["teacher_tracking"] = {
            "camera_id": resolved_cam_id,
            "frames_processed": frames_processed,
            "sample_fps": eff_fps,
            "board_usage_pct": board_usage_pct,
            "durations_sec": summary.get("durations", {}),
            "zone_percentages": raw_pcts,
            "event_count": summary.get("event_count", 0),
        }

        db.execute(
            text(
                "UPDATE dbo.lecture_sessions "
                "SET teacher_tracking_status = :tts, board_usage_pct = :bp, "
                "teacher_zones_json = :tzj, activity_details_json = :adj "
                "WHERE session_id = :sid"
            ),
            {
                "tts": tracking_status,
                "bp": board_usage_pct,
                "tzj": json.dumps(zones_payload),
                "adj": json.dumps(merged_details),
                "sid": int(session_id),
            },
        )

    return {
        "session_id": int(session_id),
        "camera_id": resolved_cam_id,
        "frames_processed": frames_processed,
        "teacher_tracking_status": tracking_status,
        "board_usage_pct": board_usage_pct,
        "zones": zones_payload,
    }
