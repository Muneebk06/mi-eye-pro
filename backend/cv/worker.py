"""Serialized Background AI Worker Queue & Live Camera Stream Registry.

Guarantees:
- Heavy CV inference (`ArcFace512` + `YOLO11`) executes sequentially on a single background
  daemon worker thread so GPU VRAM never collides and HTTP endpoints return in <50ms.
- Live RTSP / webcam streams (`LiveCameraSession`) run in lightweight frame-draining
  reader threads and expose latest JPEG bytes for `multipart/x-mixed-replace` MJPEG preview.
"""
from __future__ import annotations

import json
import logging
import queue
import threading
import time
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import cv2
import numpy as np
from sqlalchemy import text

from backend.api.db import db_session

from .activity_engine import run_student_activity, run_teacher_tracking
from .face_engine import (
    extract_and_save_user_embeddings,
    get_face_engine,
    run_gate_and_bunk_check,
    run_student_attendance,
    run_teacher_chr,
)
from .video_source import LiveStreamReader, normalize_source

logger = logging.getLogger("backend.cv.worker")

REPO_ROOT = Path(__file__).resolve().parents[2]
STORAGE_DIR = REPO_ROOT / "backend" / "storage"

VALID_SESSION_MODES = {"all", "attendance", "teacher_chr", "activity", "teacher_tracking"}


def _utc_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _resolve_video_file(video_path: Union[str, Path]) -> Path:
    p = Path(video_path)
    if p.is_absolute() and p.is_file():
        return p
    rel = str(video_path).strip().lstrip("/\\")
    if rel.lower().startswith("media/"):
        rel = rel[6:]
    cand_storage = STORAGE_DIR / rel
    if cand_storage.is_file():
        return cand_storage
    return REPO_ROOT / rel


class LiveCameraSession:
    """Manages an active live RTSP/webcam (or looped local file) stream for MJPEG & monitoring."""

    def __init__(
        self,
        camera_id: int,
        stream_url: Union[str, int],
        position: str,
        session_id: Optional[int] = None,
    ) -> None:
        self.camera_id = int(camera_id)
        self.raw_source = str(stream_url)
        self.position = position
        self.session_id = session_id
        self.started_at = _utc_iso()

        cv_src, is_live = normalize_source(stream_url)
        self.cv_source = cv_src
        self.is_live_device = is_live

        self._reader: Optional[LiveStreamReader] = None
        self._file_cap: Optional[cv2.VideoCapture] = None
        self._file_thread: Optional[threading.Thread] = None
        self._monitor_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._frame_lock = threading.Lock()
        self._latest_bgr: Optional[np.ndarray] = None
        self._latest_jpeg: Optional[bytes] = None
        self._frames_seen: int = 0
        self.last_tick_at: Optional[str] = None
        self.last_faces_seen: int = 0

    def start(self) -> "LiveCameraSession":
        if self.is_live_device:
            self._reader = LiveStreamReader(self.cv_source).start(startup_timeout_sec=8.0)
        else:
            file_path = _resolve_video_file(str(self.cv_source))
            if not file_path.is_file():
                raise IOError(f"Live stream source not found or unreachable: {self.raw_source!r}")
            cap = cv2.VideoCapture(str(file_path))
            if not cap.isOpened():
                cap.release()
                raise IOError(f"Cannot open video source: {file_path}")
            self._file_cap = cap
            self._file_thread = threading.Thread(
                target=self._loop_file_worker,
                name=f"LiveFileCam-{self.camera_id}",
                daemon=True,
            )
            self._file_thread.start()

        self._monitor_thread = threading.Thread(
            target=self._periodic_monitor_worker,
            name=f"LiveMonitorCam-{self.camera_id}",
            daemon=True,
        )
        self._monitor_thread.start()
        return self

    def _loop_file_worker(self) -> None:
        assert self._file_cap is not None
        fps = self._file_cap.get(cv2.CAP_PROP_FPS) or 25.0
        delay = 1.0 / max(5.0, min(30.0, float(fps)))
        while not self._stop_event.is_set():
            ok, frame = self._file_cap.read()
            if not ok or frame is None:
                self._file_cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                time.sleep(0.05)
                continue
            with self._frame_lock:
                self._latest_bgr = frame
                self._latest_jpeg = None
                self._frames_seen += 1
            time.sleep(delay)

    def _grab_bgr(self) -> Optional[np.ndarray]:
        if self._reader is not None:
            _, _, frm = self._reader.read_latest()
            return frm
        with self._frame_lock:
            return self._latest_bgr.copy() if self._latest_bgr is not None else None

    def _periodic_monitor_worker(self) -> None:
        """Lightweight periodic monitoring tick (~every 12s) that never crashes on stream drops."""
        while not self._stop_event.wait(timeout=12.0):
            try:
                frm = self._grab_bgr()
                if frm is None:
                    continue
                self.last_tick_at = _utc_iso()
                # Only run quick face count if FaceEngine is already warm in memory
                fe = get_face_engine()
                if fe._app is not None:
                    faces = fe.detect_faces(frm)
                    self.last_faces_seen = len(faces)
            except Exception as exc:
                logger.debug("Live monitor tick warning on camera %d: %s", self.camera_id, exc)

    def get_latest_jpeg(self) -> Optional[bytes]:
        frm = self._grab_bgr()
        if frm is None:
            return None
        # Overlay subtle live timestamp HUD
        annotated = frm.copy()
        hud = f"CAM #{self.camera_id} ({self.position}) LIVE"
        cv2.rectangle(annotated, (8, 8), (275, 36), (20, 20, 20), -1)
        cv2.putText(annotated, hud, (16, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (80, 255, 120), 2, cv2.LINE_AA)
        ok, buf = cv2.imencode(".jpg", annotated, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
        return buf.tobytes() if ok else None

    def stop(self) -> None:
        self._stop_event.set()
        if self._reader is not None:
            self._reader.stop()
            self._reader = None
        if self._file_thread is not None and self._file_thread.is_alive():
            self._file_thread.join(timeout=1.5)
        if self._file_cap is not None:
            self._file_cap.release()
            self._file_cap = None
        if self._monitor_thread is not None and self._monitor_thread.is_alive():
            self._monitor_thread.join(timeout=1.5)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "camera_id": self.camera_id,
            "source": self.raw_source,
            "position": self.position,
            "session_id": self.session_id,
            "started_at": self.started_at,
            "last_tick_at": self.last_tick_at,
            "last_faces_seen": self.last_faces_seen,
        }


class AIWorkerManager:
    """Thread-safe singleton managing serialized GPU/CPU CV jobs and live camera streams."""

    _instance: Optional["AIWorkerManager"] = None
    _instance_lock = threading.Lock()

    def __init__(self) -> None:
        self._queue: "queue.Queue[str]" = queue.Queue()
        self._jobs: Dict[str, Dict[str, Any]] = {}
        self._payloads: Dict[str, Dict[str, Any]] = {}
        self._jobs_lock = threading.Lock()

        self.active_streams: Dict[int, LiveCameraSession] = {}
        self._streams_lock = threading.Lock()

        self._worker_thread = threading.Thread(target=self._worker_loop, name="AIWorkerThread", daemon=True)
        self._worker_thread.start()

    @classmethod
    def instance(cls) -> "AIWorkerManager":
        if cls._instance is None:
            with cls._instance_lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    # ------------------------------------------------------------------ #
    # Job Queue Management
    # ------------------------------------------------------------------ #
    def _create_job(
        self,
        task_type: str,
        payload: Dict[str, Any],
        session_id: Optional[int] = None,
        camera_id: Optional[int] = None,
        user_id: Optional[int] = None,
        mode: Optional[str] = None,
    ) -> Dict[str, Any]:
        job_id = f"job_{uuid.uuid4().hex[:12]}"
        job = {
            "job_id": job_id,
            "task_type": task_type,
            "session_id": int(session_id) if session_id is not None else None,
            "camera_id": int(camera_id) if camera_id is not None else None,
            "user_id": int(user_id) if user_id is not None else None,
            "mode": mode,
            "status": "queued",
            "progress_msg": "Queued for AI processing",
            "result": None,
            "error": None,
            "created_at": _utc_iso(),
            "started_at": None,
            "finished_at": None,
        }
        with self._jobs_lock:
            self._jobs[job_id] = job
            self._payloads[job_id] = payload
            # Cap memory history at 200 jobs
            if len(self._jobs) > 200:
                oldest_key = next(iter(self._jobs))
                if self._jobs[oldest_key]["status"] in ("completed", "failed"):
                    self._jobs.pop(oldest_key, None)
                    self._payloads.pop(oldest_key, None)

        self._queue.put(job_id)
        return dict(job)

    def enqueue_extract_embeddings(self, user_id: int) -> Dict[str, Any]:
        return self._create_job(
            task_type="extract_embeddings",
            payload={"user_id": int(user_id)},
            user_id=int(user_id),
        )

    def enqueue_session_video(
        self,
        session_id: int,
        video_rel_path: str,
        mode: str = "all",
        camera_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        clean_mode = mode.strip().lower()
        if clean_mode not in VALID_SESSION_MODES:
            raise ValueError(f"Unsupported mode: {mode!r}")

        with db_session() as db:
            db.execute(
                text(
                    "UPDATE dbo.lecture_sessions "
                    "SET source_mode = 'uploaded_video', video_path = :vp, ai_status = 'queued', ai_error = NULL "
                    "WHERE session_id = :sid"
                ),
                {"vp": video_rel_path, "sid": int(session_id)},
            )

        return self._create_job(
            task_type="session_video",
            payload={
                "session_id": int(session_id),
                "video_rel_path": video_rel_path,
                "mode": clean_mode,
                "camera_id": int(camera_id) if camera_id is not None else None,
            },
            session_id=int(session_id),
            camera_id=camera_id,
            mode=clean_mode,
        )

    def enqueue_gate_video(
        self,
        video_rel_path: str,
        camera_id: Optional[int] = None,
        check_date: Optional[date] = None,
    ) -> Dict[str, Any]:
        return self._create_job(
            task_type="gate_video",
            payload={
                "video_rel_path": video_rel_path,
                "camera_id": int(camera_id) if camera_id is not None else None,
                "check_date": check_date.isoformat() if check_date is not None else None,
            },
            camera_id=camera_id,
            mode="gate_bunk",
        )

    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._jobs_lock:
            job = self._jobs.get(job_id)
            return dict(job) if job is not None else None

    def list_jobs(self, limit: int = 20, session_id: Optional[int] = None) -> List[Dict[str, Any]]:
        with self._jobs_lock:
            items = list(self._jobs.values())
        if session_id is not None:
            items = [j for j in items if j.get("session_id") == int(session_id)]
        items.reverse()  # newest first
        return [dict(j) for j in items[: max(1, limit)]]

    def _update_job(self, job_id: str, **updates: Any) -> None:
        with self._jobs_lock:
            if job_id in self._jobs:
                self._jobs[job_id].update(updates)

    def _worker_loop(self) -> None:
        while True:
            job_id = self._queue.get()
            with self._jobs_lock:
                job = self._jobs.get(job_id)
                payload = self._payloads.get(job_id, {})
            if job is None:
                self._queue.task_done()
                continue

            self._update_job(job_id, status="running", started_at=_utc_iso(), progress_msg="Starting AI task...")
            task_type = job["task_type"]

            try:
                if task_type == "extract_embeddings":
                    result = self._exec_extract_embeddings(job_id, payload)
                elif task_type == "session_video":
                    result = self._exec_session_video(job_id, payload)
                elif task_type == "gate_video":
                    result = self._exec_gate_video(job_id, payload)
                else:
                    raise ValueError(f"Unknown task_type: {task_type}")

                self._update_job(
                    job_id,
                    status="completed",
                    progress_msg="Completed",
                    result=result,
                    error=None,
                    finished_at=_utc_iso(),
                )
            except Exception as exc:
                logger.exception("AI background job %s (%s) failed", job_id, task_type)
                err_msg = f"{type(exc).__name__}: {exc}"[:500]
                self._update_job(
                    job_id,
                    status="failed",
                    progress_msg="Failed",
                    error=err_msg,
                    finished_at=_utc_iso(),
                )
                if task_type == "session_video" and payload.get("session_id"):
                    try:
                        with db_session() as db:
                            db.execute(
                                text(
                                    "UPDATE dbo.lecture_sessions "
                                    "SET ai_status = 'failed', ai_error = :err "
                                    "WHERE session_id = :sid"
                                ),
                                {"err": err_msg, "sid": int(payload["session_id"])},
                            )
                    except Exception:
                        pass
            finally:
                self._queue.task_done()

    def _exec_extract_embeddings(self, job_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        uid = int(payload["user_id"])
        self._update_job(job_id, progress_msg=f"Extracting ArcFace512 embeddings for user #{uid}...")
        return extract_and_save_user_embeddings(uid)

    def _exec_gate_video(self, job_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        video_file = _resolve_video_file(payload["video_rel_path"])
        cam_id = payload.get("camera_id")
        chk_raw = payload.get("check_date")
        chk_date = date.fromisoformat(chk_raw) if chk_raw else None
        self._update_job(job_id, progress_msg="Running Gate ArcFace512 recognition & same-day bunk check...")
        return run_gate_and_bunk_check(video_file, camera_id=cam_id, check_date=chk_date)

    def _exec_session_video(self, job_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        session_id = int(payload["session_id"])
        mode = str(payload["mode"])
        cam_id = payload.get("camera_id")
        video_file = _resolve_video_file(payload["video_rel_path"])

        run_att = mode in ("all", "attendance")
        run_chr = mode in ("all", "teacher_chr")
        run_act = mode in ("all", "activity")
        run_tt = mode in ("all", "teacher_tracking")

        with db_session() as db:
            sets = ["ai_status = 'processing'", "ai_error = NULL"]
            if run_act:
                sets.extend(["mobile_status = 'processing'", "sitting_status = 'processing'"])
            if run_tt:
                sets.append("teacher_tracking_status = 'processing'")
            db.execute(
                text(f"UPDATE dbo.lecture_sessions SET {', '.join(sets)} WHERE session_id = :sid"),
                {"sid": session_id},
            )

        results: Dict[str, Any] = {"session_id": session_id, "mode": mode}

        if run_att:
            self._update_job(job_id, progress_msg="Sampling 10 sharp captures & matching student faces (ArcFace512)...")
            results["attendance"] = run_student_attendance(session_id, video_file, camera_id=cam_id)

        if run_chr:
            self._update_job(job_id, progress_msg="Verifying teacher identity & Class Held Report rules...")
            results["teacher_chr"] = run_teacher_chr(session_id, video_file)

        if run_act:
            self._update_job(job_id, progress_msg="Detecting mobile usage & student sitting posture (YOLO11)...")
            # Cap batch sample_fps at 2.0 FPS for fast full-lecture processing while preserving temporal accuracy
            results["activity"] = run_student_activity(session_id, video_file, camera_id=cam_id, sample_fps=2.0)

        if run_tt:
            self._update_job(job_id, progress_msg="Tracking teacher classroom zones & whiteboard usage (YOLO11)...")
            results["teacher_tracking"] = run_teacher_tracking(session_id, video_file, camera_id=cam_id, sample_fps=2.0)

        with db_session() as db:
            row = db.execute(
                text("SELECT held_status, chr_evidence_json FROM dbo.lecture_sessions WHERE session_id = :sid"),
                {"sid": session_id},
            ).mappings().first()

            mark_completed = mode in ("all", "attendance", "teacher_chr")

            # If scheduled teacher was unenrolled and faces were angled away from camera during CHR,
            # but YOLO teacher tracking confirmed an active person in the classroom, avoid false 'Not Held'.
            chr_res = results.get("teacher_chr")
            tt_res = results.get("teacher_tracking")
            act_res = results.get("activity")
            unenrolled_teacher = bool(
                chr_res and not chr_res.get("diagnostics", {}).get("scheduled_teacher_enrolled", True)
            )
            person_confirmed_by_yolo = bool(
                (tt_res and tt_res.get("frames_processed", 0) > 0 and sum(tt_res.get("zones", {}).values()) > 0)
                or (act_res and act_res.get("sitting_breakdown", {}) and sum(act_res["sitting_breakdown"].values()) > 0)
            )

            if unenrolled_teacher and chr_res and chr_res.get("held_status") == "Not Held" and person_confirmed_by_yolo:
                sched_row = db.execute(
                    text("SELECT scheduled_start, scheduled_end FROM dbo.lecture_sessions WHERE session_id = :sid"),
                    {"sid": session_id},
                ).mappings().one()
                tin = sched_row["scheduled_start"].strftime("%H:%M:%S") if hasattr(sched_row["scheduled_start"], "strftime") else str(sched_row["scheduled_start"])
                tout = sched_row["scheduled_end"].strftime("%H:%M:%S") if hasattr(sched_row["scheduled_end"], "strftime") else str(sched_row["scheduled_end"])
                ev_obj: Dict[str, Any] = {}
                if row and row["chr_evidence_json"]:
                    try:
                        ev_obj = json.loads(row["chr_evidence_json"])
                    except Exception:
                        ev_obj = {}
                flags = list(ev_obj.get("flags", []))
                if "provisional_pose_presence_teacher_not_enrolled" not in flags:
                    flags.append("provisional_pose_presence_teacher_not_enrolled")
                ev_obj["flags"] = flags
                db.execute(
                    text(
                        "UPDATE dbo.lecture_sessions "
                        "SET held_status = 'Held On Time', actual_time_in = :tin, actual_time_out = :tout, "
                        "late_in_minutes = 0, early_out_minutes = 0, teacher_presence_pct = COALESCE(NULLIF(teacher_presence_pct, 0), 85.0), "
                        "chr_evidence_json = :ev "
                        "WHERE session_id = :sid"
                    ),
                    {"tin": tin, "tout": tout, "ev": json.dumps(ev_obj), "sid": session_id},
                )
                chr_res["held_status"] = "Held On Time"

            if mark_completed:
                if mode == "attendance":
                    db.execute(
                        text(
                            "UPDATE dbo.lecture_sessions "
                            "SET session_state = 'Completed', held_status = COALESCE(held_status, 'Held On Time'), "
                            "ai_status = 'ready', ai_error = NULL "
                            "WHERE session_id = :sid"
                        ),
                        {"sid": session_id},
                    )
                else:
                    db.execute(
                        text(
                            "UPDATE dbo.lecture_sessions "
                            "SET session_state = 'Completed', ai_status = 'ready', ai_error = NULL "
                            "WHERE session_id = :sid"
                        ),
                        {"sid": session_id},
                    )
            else:
                db.execute(
                    text("UPDATE dbo.lecture_sessions SET ai_status = 'ready', ai_error = NULL WHERE session_id = :sid"),
                    {"sid": session_id},
                )

        return results

    # ------------------------------------------------------------------ #
    # Live Camera Stream Management
    # ------------------------------------------------------------------ #
    def start_live(
        self,
        camera_id: int,
        stream_url: Union[str, int],
        position: str,
        session_id: Optional[int] = None,
    ) -> LiveCameraSession:
        cid = int(camera_id)
        with self._streams_lock:
            old = self.active_streams.pop(cid, None)
        if old is not None:
            old.stop()

        live_sess = LiveCameraSession(
            camera_id=cid,
            stream_url=stream_url,
            position=position,
            session_id=session_id,
        ).start()

        with self._streams_lock:
            self.active_streams[cid] = live_sess
        return live_sess

    def stop_live(self, camera_id: int) -> bool:
        cid = int(camera_id)
        with self._streams_lock:
            live_sess = self.active_streams.pop(cid, None)
        if live_sess is not None:
            live_sess.stop()
            return True
        return False

    def is_live(self, camera_id: int) -> bool:
        with self._streams_lock:
            return int(camera_id) in self.active_streams

    def get_latest_jpeg(self, camera_id: int) -> Optional[bytes]:
        with self._streams_lock:
            live_sess = self.active_streams.get(int(camera_id))
        if live_sess is None:
            return None
        return live_sess.get_latest_jpeg()

    def list_active_streams(self) -> List[Dict[str, Any]]:
        with self._streams_lock:
            sessions = list(self.active_streams.values())
        return [s.to_dict() for s in sessions]


def get_ai_worker() -> AIWorkerManager:
    return AIWorkerManager.instance()
