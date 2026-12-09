"""AI orchestration router: runtime status, enrollment jobs, session/gate video runners, and live MJPEG camera streaming."""
from __future__ import annotations

import shutil
import time
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, Generator, List, Optional

import jwt
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.cv.video_source import get_runtime_profile
from backend.cv.worker import VALID_SESSION_MODES, get_ai_worker

from ..deps import USER_SELECT, get_current_user, get_db, require_roles
from ..security import decode_access_token

router = APIRouter(prefix="/api/ai", tags=["ai"])

STORAGE_DIR = Path(__file__).resolve().parents[2] / "storage"
VIDEOS_DIR = STORAGE_DIR / "videos"
ALLOWED_VIDEO_EXTS = {".mp4", ".avi", ".mkv", ".mov"}


class StartLiveRequest(BaseModel):
    stream_url_override: Optional[str] = None
    session_id: Optional[int] = None


def _authenticate_header_or_query_token(
    request: Request,
    token: Optional[str],
    db: Session,
) -> Dict[str, Any]:
    """Validate JWT from `Authorization: Bearer <jwt>` OR `?token=<jwt>` (for `<img src=...>` MJPEG)."""
    raw_token: Optional[str] = None
    auth_header = request.headers.get("authorization") or ""
    if auth_header.lower().startswith("bearer "):
        raw_token = auth_header[7:].strip()
    if not raw_token and token:
        raw_token = token.strip()

    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        claims = decode_access_token(raw_token)
        uid = int(claims["sub"])
    except (jwt.PyJWTError, KeyError, ValueError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    row = db.execute(text(USER_SELECT + "WHERE u.user_id = :uid"), {"uid": uid}).mappings().first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    if not row["is_active"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is inactive")
    return dict(row)


def _save_uploaded_video(upload: UploadFile, prefix: str) -> str:
    """Stream uploaded video file to `backend/storage/videos/` and return `/media`-relative path."""
    orig_name = (upload.filename or "upload.mp4").strip()
    ext = Path(orig_name).suffix.lower() or ".mp4"
    if ext not in ALLOWED_VIDEO_EXTS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported video format '{ext}'. Allowed: {', '.join(sorted(ALLOWED_VIDEO_EXTS))}",
        )

    VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    fname = f"{prefix}_{stamp}_{uuid.uuid4().hex[:6]}{ext}"
    dest = VIDEOS_DIR / fname

    with dest.open("wb") as out_f:
        shutil.copyfileobj(upload.file, out_f)

    if dest.stat().st_size == 0:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded video file is empty")

    return f"videos/{fname}"


# --------------------------------------------------------------------------- #
# Status & Jobs
# --------------------------------------------------------------------------- #
@router.get("/status")
def ai_status(
    _user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    profile = get_runtime_profile()
    worker = get_ai_worker()
    streams = worker.list_active_streams()
    active_provider = profile.onnx_providers[0] if profile.onnx_providers else "CPUExecutionProvider"
    return {
        "runtime": profile.to_dict(),
        "active_onnx_provider": active_provider,
        "active_camera_ids": [int(s["camera_id"]) for s in streams],
        "active_streams": streams,
        "recent_jobs": worker.list_jobs(limit=20),
    }


@router.get("/jobs")
def list_ai_jobs(
    limit: int = Query(default=20, ge=1, le=100),
    session_id: Optional[int] = Query(default=None),
    _user: Dict[str, Any] = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    return get_ai_worker().list_jobs(limit=limit, session_id=session_id)


@router.get("/jobs/{job_id}")
def get_ai_job(
    job_id: str,
    _user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    job = get_ai_worker().get_job(job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="AI job not found")
    return job


# --------------------------------------------------------------------------- #
# Enrollment & Video Processing Jobs
# --------------------------------------------------------------------------- #
@router.post("/enroll/{user_id}")
def enroll_user_embeddings(
    user_id: int,
    _admin: Dict[str, Any] = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    exists = db.execute(
        text("SELECT user_id FROM dbo.users WHERE user_id = :uid"),
        {"uid": user_id},
    ).scalar_one_or_none()
    if exists is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    job = get_ai_worker().enqueue_extract_embeddings(user_id)
    return {"job_id": job["job_id"], "status": job["status"], "user_id": user_id}


@router.post("/sessions/{session_id}/process-video", status_code=status.HTTP_202_ACCEPTED)
def process_session_video(
    session_id: int,
    video: UploadFile = File(...),
    mode: str = Form(default="all"),
    camera_id: Optional[int] = Form(default=None),
    user: Dict[str, Any] = Depends(require_roles("admin", "teacher")),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    clean_mode = mode.strip().lower()
    if clean_mode not in VALID_SESSION_MODES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"mode must be one of: {', '.join(sorted(VALID_SESSION_MODES))}",
        )

    sess = db.execute(
        text("SELECT session_id, teacher_id FROM dbo.lecture_sessions WHERE session_id = :sid"),
        {"sid": session_id},
    ).mappings().first()
    if sess is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lecture session not found")

    if user["role"].lower() == "teacher" and int(sess["teacher_id"]) != int(user["user_id"]):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Teachers can only process videos for their own lecture sessions",
        )

    if camera_id is not None:
        cam_exists = db.execute(
            text("SELECT camera_id FROM dbo.cameras WHERE camera_id = :cid"),
            {"cid": camera_id},
        ).scalar_one_or_none()
        if cam_exists is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")

    rel_video_path = _save_uploaded_video(video, prefix=f"session_{session_id}")
    job = get_ai_worker().enqueue_session_video(
        session_id=session_id,
        video_rel_path=rel_video_path,
        mode=clean_mode,
        camera_id=camera_id,
    )
    return {
        "job_id": job["job_id"],
        "status": job["status"],
        "session_id": session_id,
        "mode": clean_mode,
        "video_path": rel_video_path,
    }


@router.post("/gate/process-video", status_code=status.HTTP_202_ACCEPTED)
def process_gate_video(
    video: UploadFile = File(...),
    camera_id: Optional[int] = Form(default=None),
    check_date: Optional[date] = Form(default=None),
    _admin: Dict[str, Any] = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    if camera_id is not None:
        cam_exists = db.execute(
            text("SELECT camera_id FROM dbo.cameras WHERE camera_id = :cid"),
            {"cid": camera_id},
        ).scalar_one_or_none()
        if cam_exists is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")

    rel_video_path = _save_uploaded_video(video, prefix="gate")
    job = get_ai_worker().enqueue_gate_video(
        video_rel_path=rel_video_path,
        camera_id=camera_id,
        check_date=check_date,
    )
    return {
        "job_id": job["job_id"],
        "status": job["status"],
        "video_path": rel_video_path,
        "check_date": (check_date or date.today()).isoformat(),
    }


# --------------------------------------------------------------------------- #
# Live Camera Stream Controls & MJPEG Feed
# --------------------------------------------------------------------------- #
@router.post("/cameras/{camera_id}/start-live")
def start_camera_live(
    camera_id: int,
    body: Optional[StartLiveRequest] = None,
    _admin: Dict[str, Any] = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    cam = db.execute(
        text("SELECT camera_id, position, stream_url FROM dbo.cameras WHERE camera_id = :cid"),
        {"cid": camera_id},
    ).mappings().first()
    if cam is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")

    override = (body.stream_url_override or "").strip() if body else ""
    source_str = override or (cam["stream_url"] or "").strip()
    if not source_str:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Camera has no stream_url configured (set an RTSP URL or '0' for webcam)",
        )

    sess_id = body.session_id if body else None
    try:
        live = get_ai_worker().start_live(
            camera_id=camera_id,
            stream_url=source_str,
            position=str(cam["position"]),
            session_id=sess_id,
        )
    except (IOError, OSError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Could not connect to camera stream ({source_str}): {exc}",
        ) from exc

    return {"camera_id": camera_id, "active": True, "source": live.raw_source}


@router.post("/cameras/{camera_id}/stop-live")
def stop_camera_live(
    camera_id: int,
    _admin: Dict[str, Any] = Depends(require_roles("admin")),
) -> Dict[str, Any]:
    get_ai_worker().stop_live(camera_id)
    return {"camera_id": camera_id, "active": False}


def _mjpeg_stream(camera_id: int) -> Generator[bytes, None, None]:
    worker = get_ai_worker()
    while worker.is_live(camera_id):
        jpeg = worker.get_latest_jpeg(camera_id)
        if jpeg is not None:
            yield (
                b"--frame\r\n"
                b"Content-Type: image/jpeg\r\n"
                b"Content-Length: " + str(len(jpeg)).encode("ascii") + b"\r\n\r\n" + jpeg + b"\r\n"
            )
        time.sleep(0.1)


@router.get("/cameras/{camera_id}/live")
def stream_camera_live(
    camera_id: int,
    request: Request,
    token: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    _authenticate_header_or_query_token(request, token, db)

    worker = get_ai_worker()
    if not worker.is_live(camera_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Camera live stream is not active. Start the live stream first.",
        )

    return StreamingResponse(
        _mjpeg_stream(camera_id),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )
