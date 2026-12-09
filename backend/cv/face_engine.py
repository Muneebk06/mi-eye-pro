"""Unified ArcFace512 (InsightFace buffalo_l) engine wired directly to MEyeProDB.

Covers all 3 facial recognition workflows using a single lazy-loaded ONNXRuntime model:
1. 4-Photo Face Enrollment (`extract_and_save_user_embeddings`) -> `dbo.face_embeddings`
2. Student 10-Capture Attendance (`run_student_attendance`) -> `dbo.session_captures` & `dbo.attendance`
3. Teacher CHR Verification (`run_teacher_chr`) -> `chr_rules.build_chr_report` & `dbo.lecture_sessions`
4. Gate Entry & Bunk Cross-Check (`run_gate_and_bunk_check`) -> `dbo.student_alerts`
"""
from __future__ import annotations

import importlib.util
import json
import logging
import sys
import threading
import types
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import cv2
import numpy as np
from sklearn.svm import SVC
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.api.db import db_session

from .video_source import VideoSource, ensure_windows_cuda_dlls, get_runtime_profile

logger = logging.getLogger("backend.cv.face_engine")

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_chr_rules_without_dlib():
    """Load `backend/teacher_module/chr_rules.py` without triggering `teacher_module/__init__.py` (which imports dlib)."""
    pkg_name = "_meye_chr_pkg"
    if f"{pkg_name}.chr_rules" in sys.modules:
        return sys.modules[f"{pkg_name}.chr_rules"].build_chr_report

    tm_dir = REPO_ROOT / "backend" / "teacher_module"
    pkg = types.ModuleType(pkg_name)
    pkg.__path__ = [str(tm_dir)]
    sys.modules[pkg_name] = pkg

    cfg_spec = importlib.util.spec_from_file_location(f"{pkg_name}.config", tm_dir / "config.py")
    assert cfg_spec is not None and cfg_spec.loader is not None
    cfg_mod = importlib.util.module_from_spec(cfg_spec)
    sys.modules[f"{pkg_name}.config"] = cfg_mod
    setattr(pkg, "config", cfg_mod)
    cfg_spec.loader.exec_module(cfg_mod)

    rules_spec = importlib.util.spec_from_file_location(f"{pkg_name}.chr_rules", tm_dir / "chr_rules.py")
    assert rules_spec is not None and rules_spec.loader is not None
    rules_mod = importlib.util.module_from_spec(rules_spec)
    sys.modules[f"{pkg_name}.chr_rules"] = rules_mod
    rules_spec.loader.exec_module(rules_mod)
    return rules_mod.build_chr_report


build_chr_report = _load_chr_rules_without_dlib()
STORAGE_DIR = REPO_ROOT / "backend" / "storage"
CAPTURES_DIR = STORAGE_DIR / "captures"
OUTPUTS_DIR = STORAGE_DIR / "outputs"
SNAPSHOTS_DIR = STORAGE_DIR / "snapshots"

DET_SIZE: Tuple[int, int] = (640, 640)
MIN_BLUR_VARIANCE: float = 30.0
COSINE_THRESHOLD: float = 0.42
MODEL_NAME: str = "ArcFace512"

COLOR_KNOWN = (79, 158, 46)
COLOR_UNKNOWN = (60, 60, 200)
COLOR_SKIPPED = (140, 140, 140)


# --------------------------------------------------------------------------- #
# Serialization helpers
# --------------------------------------------------------------------------- #
def embedding_to_bytes(embedding: np.ndarray) -> bytes:
    """Serialize a 512-D float32 ArcFace vector to 2048 raw bytes."""
    arr = np.asarray(embedding, dtype=np.float32).reshape(-1)
    if arr.shape[0] != 512:
        raise ValueError(f"Expected 512-D embedding, got shape {arr.shape}")
    return arr.tobytes()


def bytes_to_embedding(raw: bytes) -> np.ndarray:
    """Deserialize 2048 raw bytes from VARBINARY back into a normalized 512-D float32 vector."""
    vec = np.frombuffer(raw, dtype=np.float32).copy()
    norm = float(np.linalg.norm(vec))
    if norm > 1e-9:
        vec = vec / norm
    return vec


def _fmt_time_str(val: Any) -> str:
    if isinstance(val, time):
        return val.strftime("%H:%M:%S")
    if isinstance(val, str) and val.strip():
        return val.strip()
    return "08:30:00"


def _add_seconds_to_clock(clock_str: str, offset_sec: float) -> str:
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            dt = datetime.strptime(clock_str, fmt)
            return (dt + timedelta(seconds=float(offset_sec))).strftime("%H:%M:%S")
        except ValueError:
            continue
    return "08:30:00"


def _resolve_photo_path(raw_path: str) -> Path:
    p = Path(raw_path)
    if p.is_absolute() and p.is_file():
        return p
    rel = raw_path.strip().lstrip("/\\")
    if rel.lower().startswith("media/"):
        rel = rel[6:]
    cand_storage = STORAGE_DIR / rel
    if cand_storage.is_file():
        return cand_storage
    cand_repo = REPO_ROOT / rel
    return cand_repo


def _parse_roi(roi_json: Optional[str]) -> Tuple[float, float, float, float]:
    """Parse camera ROI JSON as normalized (x_min, y_min, x_max, y_max); defaults to full frame."""
    if not roi_json:
        return (0.0, 0.0, 1.0, 1.0)
    try:
        data = json.loads(roi_json)
        if isinstance(data, dict):
            x1 = float(data.get("x_min", data.get("x1", 0.0)))
            y1 = float(data.get("y_min", data.get("y1", 0.0)))
            x2 = float(data.get("x_max", data.get("x2", 1.0)))
            y2 = float(data.get("y_max", data.get("y2", 1.0)))
            if 0.0 <= x1 < x2 <= 1.0 and 0.0 <= y1 < y2 <= 1.0:
                return (x1, y1, x2, y2)
    except Exception:
        pass
    return (0.0, 0.0, 1.0, 1.0)


# --------------------------------------------------------------------------- #
# Enrolled Identity Store + Linear SVM / Cosine Matcher
# --------------------------------------------------------------------------- #
@dataclass
class EnrolledIdentity:
    user_id: int
    full_name: str
    role: str
    identifier: str  # ARID No. for students, Employee No. for teachers
    embeddings: List[np.ndarray]
    centroid: np.ndarray


class IdentityClassifier:
    """Abdullah v10 Linear SVM + Cosine centroid verification with 1-person fallback."""

    def __init__(self, cosine_threshold: float = COSINE_THRESHOLD) -> None:
        self.cosine_threshold = float(cosine_threshold)
        self.identities: Dict[int, EnrolledIdentity] = {}
        self.svm: Optional[SVC] = None

    def fit(self, records: Sequence[EnrolledIdentity]) -> None:
        self.identities = {rec.user_id: rec for rec in records if rec.embeddings}
        self.svm = None
        if len(self.identities) < 2:
            return

        X: List[np.ndarray] = []
        y: List[int] = []
        for uid, rec in self.identities.items():
            for emb in rec.embeddings:
                X.append(emb)
                y.append(uid)

        svm = SVC(kernel="linear", C=1.0)
        svm.fit(np.asarray(X, dtype=np.float32), y)
        self.svm = svm

    def predict(self, embedding: np.ndarray) -> Tuple[Optional[EnrolledIdentity], float]:
        if not self.identities:
            return None, 0.0

        emb = np.asarray(embedding, dtype=np.float32)
        norm = float(np.linalg.norm(emb))
        if norm > 1e-9:
            emb = emb / norm

        if self.svm is not None:
            pred_uid = int(self.svm.predict([emb])[0])
            cand = self.identities[pred_uid]
            sim = float(np.dot(emb, cand.centroid))
        else:
            cand = None
            sim = -1.0
            for rec in self.identities.values():
                s = float(np.dot(emb, rec.centroid))
                if s > sim:
                    cand = rec
                    sim = s

        if cand is not None and sim >= self.cosine_threshold:
            return cand, sim
        return None, max(0.0, sim)


def _load_enrolled_identities(
    db: Session,
    role: str,
    section_id: Optional[int] = None,
    user_ids: Optional[Sequence[int]] = None,
) -> List[EnrolledIdentity]:
    clauses = ["u.role = :role", "u.is_active = 1", "fe.embedding_bytes IS NOT NULL"]
    params: Dict[str, Any] = {"role": role}
    if section_id is not None:
        clauses.append("u.section_id = :sid")
        params["sid"] = int(section_id)
    if user_ids:
        ph = ", ".join(f":u{i}" for i in range(len(user_ids)))
        clauses.append(f"u.user_id IN ({ph})")
        for i, uid in enumerate(user_ids):
            params[f"u{i}"] = int(uid)

    rows = db.execute(
        text(
            "SELECT u.user_id, u.full_name, u.role, u.arid_no, u.employee_no, "
            "fe.embedding_bytes, fe.flipped_embedding_bytes "
            "FROM dbo.face_embeddings AS fe "
            "JOIN dbo.users AS u ON u.user_id = fe.user_id "
            "WHERE " + " AND ".join(clauses) + " "
            "ORDER BY u.user_id, fe.photo_no"
        ),
        params,
    ).mappings().all()

    grouped: Dict[int, Dict[str, Any]] = {}
    for r in rows:
        uid = int(r["user_id"])
        entry = grouped.setdefault(
            uid,
            {
                "full_name": r["full_name"],
                "role": r["role"],
                "identifier": r["arid_no"] or r["employee_no"] or f"UID-{uid}",
                "embeddings": [],
            },
        )
        raw_emb = bytes(r["embedding_bytes"])
        if len(raw_emb) == 2048:
            entry["embeddings"].append(bytes_to_embedding(raw_emb))
        if r["flipped_embedding_bytes"] is not None:
            raw_flip = bytes(r["flipped_embedding_bytes"])
            if len(raw_flip) == 2048:
                entry["embeddings"].append(bytes_to_embedding(raw_flip))

    out: List[EnrolledIdentity] = []
    for uid, info in grouped.items():
        embs: List[np.ndarray] = info["embeddings"]
        if not embs:
            continue
        centroid = np.mean(np.stack(embs, axis=0), axis=0).astype(np.float32)
        centroid = centroid / (float(np.linalg.norm(centroid)) + 1e-9)
        out.append(
            EnrolledIdentity(
                user_id=uid,
                full_name=info["full_name"],
                role=info["role"],
                identifier=info["identifier"],
                embeddings=embs,
                centroid=centroid,
            )
        )
    return out


# --------------------------------------------------------------------------- #
# Lazy Singleton FaceEngine
# --------------------------------------------------------------------------- #
class FaceEngine:
    """Singleton wrapper around InsightFace `buffalo_l` (SCRFD + ArcFace512)."""

    _instance: Optional["FaceEngine"] = None
    _lock = threading.Lock()

    def __init__(self, det_size: Tuple[int, int] = DET_SIZE) -> None:
        self.det_size = det_size
        self._app: Any = None
        self.providers: List[str] = []
        self._model_lock = threading.RLock()

    @classmethod
    def instance(cls) -> "FaceEngine":
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    @property
    def app(self) -> Any:
        if self._app is None:
            with self._model_lock:
                if self._app is None:
                    ensure_windows_cuda_dlls()
                    from insightface.app import FaceAnalysis

                    profile = get_runtime_profile()
                    use_cuda = "CUDAExecutionProvider" in profile.onnx_providers
                    providers = profile.onnx_providers
                    model = FaceAnalysis(
                        name="buffalo_l",
                        providers=providers,
                        allowed_modules=["detection", "recognition"],
                    )
                    model.prepare(ctx_id=0 if use_cuda else -1, det_size=self.det_size)
                    self._app = model
                    self.providers = list(providers)
                    logger.info("Loaded InsightFace buffalo_l with providers=%s", self.providers)
        return self._app

    def detect_faces(self, frame_bgr: np.ndarray) -> List[Any]:
        if frame_bgr is None or frame_bgr.size == 0:
            return []
        with self._model_lock:
            return list(self.app.get(frame_bgr))

    def compute_photo_embeddings(self, image_path: Path) -> Tuple[Optional[np.ndarray], Optional[np.ndarray]]:
        """Compute `(normed_embedding, flipped_normed_embedding)` for an enrollment photo."""
        img = cv2.imread(str(image_path))
        if img is None:
            logger.warning("Could not read enrollment photo: %s", image_path)
            return None, None

        faces = self.detect_faces(img)
        if not faces:
            logger.warning("No face detected in enrollment photo: %s", image_path.name)
            return None, None

        largest = max(faces, key=lambda f: float((f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1])))
        emb = np.asarray(largest.normed_embedding, dtype=np.float32)

        flipped_faces = self.detect_faces(cv2.flip(img, 1))
        flip_emb: Optional[np.ndarray] = None
        if flipped_faces:
            largest_flip = max(flipped_faces, key=lambda f: float((f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1])))
            flip_emb = np.asarray(largest_flip.normed_embedding, dtype=np.float32)

        return emb, flip_emb


def get_face_engine() -> FaceEngine:
    return FaceEngine.instance()


# --------------------------------------------------------------------------- #
# Frame quality & annotation utilities
# --------------------------------------------------------------------------- #
def _face_in_roi(bbox: Sequence[float], frame_w: int, frame_h: int, roi: Tuple[float, float, float, float]) -> bool:
    cx = 0.5 * (float(bbox[0]) + float(bbox[2]))
    cy = 0.5 * (float(bbox[1]) + float(bbox[3]))
    return (roi[0] * frame_w <= cx <= roi[2] * frame_w) and (roi[1] * frame_h <= cy <= roi[3] * frame_h)


def _face_is_sharp(frame: np.ndarray, bbox: Sequence[float], min_variance: float = MIN_BLUR_VARIANCE) -> bool:
    fh, fw = frame.shape[:2]
    x1 = max(0, min(fw - 1, int(bbox[0])))
    y1 = max(0, min(fh - 1, int(bbox[1])))
    x2 = max(x1 + 1, min(fw, int(bbox[2])))
    y2 = max(y1 + 1, min(fh, int(bbox[3])))
    crop = frame[y1:y2, x1:x2]
    if crop.size == 0:
        return False
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var()) >= min_variance


def _draw_box_label(frame: np.ndarray, bbox: Sequence[float], label: str, color: Tuple[int, int, int]) -> None:
    x1, y1, x2, y2 = (int(v) for v in bbox[:4])
    cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)
    (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 2)
    top = max(0, y1 - th - 10)
    cv2.rectangle(frame, (x1, top), (x1 + tw + 10, top + th + 8), color, -1)
    cv2.putText(frame, label, (x1 + 5, top + th + 2), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 2)


# --------------------------------------------------------------------------- #
# 1. Enrollment Embeddings -> dbo.face_embeddings
# --------------------------------------------------------------------------- #
def extract_and_save_user_embeddings(user_id: int) -> Dict[str, Any]:
    """Read `dbo.face_embeddings` rows for `user_id`, extract ArcFace512 + flipped vectors, and save bytes."""
    engine = get_face_engine()
    processed = 0
    skipped = 0

    with db_session() as db:
        user_exists = db.execute(
            text("SELECT user_id FROM dbo.users WHERE user_id = :uid"),
            {"uid": int(user_id)},
        ).scalar_one_or_none()
        if user_exists is None:
            raise ValueError(f"User {user_id} does not exist in dbo.users")

        rows = db.execute(
            text(
                "SELECT embedding_id, photo_no, photo_path "
                "FROM dbo.face_embeddings WHERE user_id = :uid ORDER BY photo_no"
            ),
            {"uid": int(user_id)},
        ).mappings().all()

        for r in rows:
            raw_path = r["photo_path"]
            if not raw_path:
                skipped += 1
                continue
            img_path = _resolve_photo_path(str(raw_path))
            if not img_path.is_file():
                logger.warning("Enrollment photo file missing on disk: %s", img_path)
                skipped += 1
                continue

            emb, flip_emb = engine.compute_photo_embeddings(img_path)
            if emb is None:
                skipped += 1
                continue

            emb_bytes = embedding_to_bytes(emb)
            flip_bytes = embedding_to_bytes(flip_emb) if flip_emb is not None else None

            db.execute(
                text(
                    "UPDATE dbo.face_embeddings "
                    "SET embedding_bytes = :eb, flipped_embedding_bytes = :feb, "
                    "model_name = :mn, created_at = SYSUTCDATETIME() "
                    "WHERE embedding_id = :eid"
                ),
                {
                    "eb": emb_bytes,
                    "feb": flip_bytes,
                    "mn": MODEL_NAME,
                    "eid": int(r["embedding_id"]),
                },
            )
            processed += 1

    return {"user_id": int(user_id), "processed": processed, "skipped": skipped, "model_name": MODEL_NAME}


# --------------------------------------------------------------------------- #
# 2. Student 10-Capture Attendance -> dbo.session_captures & dbo.attendance
# --------------------------------------------------------------------------- #
def run_student_attendance(
    session_id: int,
    video_source: Union[str, int, Path],
    camera_id: Optional[int] = None,
    num_captures: int = 10,
    min_present: int = 8,
    cosine_threshold: float = COSINE_THRESHOLD,
) -> Dict[str, Any]:
    """Run 10-capture ArcFace512 student recognition and persist evidence + attendance to MEyeProDB."""
    if num_captures <= 0:
        raise ValueError("num_captures must be >= 1")

    with db_session() as db:
        sess = db.execute(
            text(
                "SELECT session_id, section_id, venue_id, scheduled_start, scheduled_end "
                "FROM dbo.lecture_sessions WHERE session_id = :sid"
            ),
            {"sid": int(session_id)},
        ).mappings().first()
        if sess is None:
            raise ValueError(f"Lecture session {session_id} not found")

        section_id = int(sess["section_id"])
        venue_id = int(sess["venue_id"])
        sched_start_str = _fmt_time_str(sess["scheduled_start"])

        resolved_cam_id = camera_id
        roi_json: Optional[str] = None
        if resolved_cam_id is not None:
            cam_row = db.execute(
                text("SELECT camera_id, roi_json FROM dbo.cameras WHERE camera_id = :cid"),
                {"cid": int(resolved_cam_id)},
            ).mappings().first()
            if cam_row:
                roi_json = cam_row["roi_json"]
        else:
            cam_row = db.execute(
                text(
                    "SELECT TOP 1 camera_id, roi_json FROM dbo.cameras "
                    "WHERE venue_id = :vid AND is_active = 1 "
                    "ORDER BY CASE WHEN position = 'Front' THEN 0 ELSE 1 END, camera_id"
                ),
                {"vid": venue_id},
            ).mappings().first()
            if cam_row:
                resolved_cam_id = int(cam_row["camera_id"])
                roi_json = cam_row["roi_json"]

        roster_students = db.execute(
            text(
                "SELECT user_id, full_name, arid_no FROM dbo.users "
                "WHERE role = 'student' AND is_active = 1 AND section_id = :sec "
                "ORDER BY user_id"
            ),
            {"sec": section_id},
        ).mappings().all()
        roster = [dict(r) for r in roster_students]

        enrolled = _load_enrolled_identities(db, role="student", section_id=section_id)

    roi = _parse_roi(roi_json)
    classifier = IdentityClassifier(cosine_threshold=cosine_threshold)
    classifier.fit(enrolled)
    engine = get_face_engine()

    with VideoSource(video_source) as vs:
        sampled = vs.sample_n_sharp_captures(num_captures=num_captures)

    sess_dir = CAPTURES_DIR / f"session_{int(session_id)}"
    sess_dir.mkdir(parents=True, exist_ok=True)

    # Track which 1-based capture indexes each student was detected in
    student_capture_hits: Dict[int, List[int]] = {int(s["user_id"]): [] for s in roster}
    capture_rows: List[Dict[str, Any]] = []

    for cidx0, ts_sec, raw_frame, sharpness in sampled:
        cap_no = int(cidx0) + 1  # 1..num_captures (matches frontend 1-based capture_index convention)
        raw_rel = f"captures/session_{int(session_id)}/capture_{cap_no:02d}.jpg"
        ann_rel = f"captures/session_{int(session_id)}/capture_{cap_no:02d}_annotated.jpg"

        cv2.imwrite(str(STORAGE_DIR / raw_rel), raw_frame)
        annotated = raw_frame.copy()
        fh, fw = raw_frame.shape[:2]

        faces = engine.detect_faces(raw_frame) if enrolled else []
        # Deduplicate per student within this capture, keeping highest confidence
        best_by_student: Dict[int, Dict[str, Any]] = {}

        for face in faces:
            if not _face_in_roi(face.bbox, fw, fh, roi):
                continue
            if not _face_is_sharp(raw_frame, face.bbox):
                _draw_box_label(annotated, face.bbox, "Low quality", COLOR_SKIPPED)
                continue

            matched, conf = classifier.predict(face.normed_embedding)
            bbox_int = [int(round(v)) for v in face.bbox[:4]]
            if matched is not None:
                prev = best_by_student.get(matched.user_id)
                if prev is None or conf > prev["confidence"]:
                    best_by_student[matched.user_id] = {
                        "user_id": matched.user_id,
                        "full_name": matched.full_name,
                        "arid_no": matched.identifier,
                        "confidence": round(float(conf), 4),
                        "bbox": bbox_int,
                    }
                _draw_box_label(annotated, face.bbox, f"{matched.identifier} {conf*100:.0f}%", COLOR_KNOWN)
            else:
                _draw_box_label(annotated, face.bbox, f"Unknown ({conf*100:.0f}%)", COLOR_UNKNOWN)

        for uid in best_by_student:
            if uid in student_capture_hits and cap_no not in student_capture_hits[uid]:
                student_capture_hits[uid].append(cap_no)

        cv2.imwrite(str(STORAGE_DIR / ann_rel), annotated)

        capture_rows.append(
            {
                "capture_index": cap_no,
                "captured_at": _add_seconds_to_clock(sched_start_str, ts_sec),
                "frame_image_path": raw_rel,
                "annotated_image_path": ann_rel,
                "detections": list(best_by_student.values()),
                "sharpness": sharpness,
            }
        )

    effective_total = max(1, len(capture_rows))
    present_count = 0

    with db_session() as db:
        db.execute(text("DELETE FROM dbo.session_captures WHERE session_id = :sid"), {"sid": int(session_id)})
        for cr in capture_rows:
            db.execute(
                text(
                    "INSERT INTO dbo.session_captures "
                    "(session_id, camera_id, capture_index, captured_at, frame_image_path, annotated_image_path, detections_json) "
                    "VALUES (:sid, :cid, :cidx, :cat, :fp, :ap, :dj)"
                ),
                {
                    "sid": int(session_id),
                    "cid": resolved_cam_id,
                    "cidx": cr["capture_index"],
                    "cat": cr["captured_at"],
                    "fp": cr["frame_image_path"],
                    "ap": cr["annotated_image_path"],
                    "dj": json.dumps(cr["detections"]),
                },
            )

        existing_att = {
            int(r["student_id"]): dict(r)
            for r in db.execute(
                text("SELECT attendance_id, student_id, final_status, is_override FROM dbo.attendance WHERE session_id = :sid"),
                {"sid": int(session_id)},
            ).mappings().all()
        }

        for stu in roster:
            uid = int(stu["user_id"])
            hits = sorted(student_capture_hits.get(uid, []))
            det_cnt = len(hits)
            auto_st = "Present" if det_cnt >= min_present else "Absent"

            prev_row = existing_att.get(uid)
            if prev_row is None:
                final_st = auto_st
                db.execute(
                    text(
                        "INSERT INTO dbo.attendance "
                        "(session_id, student_id, detected_count, total_captures, auto_status, final_status, is_override, override_by, detected_indexes_json) "
                        "VALUES (:sid, :uid, :dc, :tc, :ast, :fst, 0, NULL, :dij)"
                    ),
                    {
                        "sid": int(session_id),
                        "uid": uid,
                        "dc": det_cnt,
                        "tc": effective_total,
                        "ast": auto_st,
                        "fst": final_st,
                        "dij": json.dumps(hits),
                    },
                )
            elif bool(prev_row["is_override"]):
                # Preserve manual Teacher override or approved Dispute final_status
                final_st = str(prev_row["final_status"])
                db.execute(
                    text(
                        "UPDATE dbo.attendance "
                        "SET detected_count = :dc, total_captures = :tc, auto_status = :ast, "
                        "detected_indexes_json = :dij, updated_at = SYSUTCDATETIME() "
                        "WHERE attendance_id = :aid"
                    ),
                    {
                        "dc": det_cnt,
                        "tc": effective_total,
                        "ast": auto_st,
                        "dij": json.dumps(hits),
                        "aid": int(prev_row["attendance_id"]),
                    },
                )
            else:
                final_st = auto_st
                db.execute(
                    text(
                        "UPDATE dbo.attendance "
                        "SET detected_count = :dc, total_captures = :tc, auto_status = :ast, final_status = :fst, "
                        "detected_indexes_json = :dij, updated_at = SYSUTCDATETIME() "
                        "WHERE attendance_id = :aid"
                    ),
                    {
                        "dc": det_cnt,
                        "tc": effective_total,
                        "ast": auto_st,
                        "fst": final_st,
                        "dij": json.dumps(hits),
                        "aid": int(prev_row["attendance_id"]),
                    },
                )

            if final_st == "Present":
                present_count += 1

    return {
        "session_id": int(session_id),
        "captures_saved": len(capture_rows),
        "enrolled_students_loaded": len(enrolled),
        "roster_size": len(roster),
        "present_count": present_count,
        "absent_count": max(0, len(roster) - present_count),
        "min_present_rule": f"{min_present}/{effective_total}",
    }


# --------------------------------------------------------------------------- #
# 3. Teacher Verification & Class Held Report -> dbo.lecture_sessions
# --------------------------------------------------------------------------- #
def run_teacher_chr(
    session_id: int,
    video_source: Union[str, int, Path],
    video_start_clock: Optional[str] = None,
    cosine_threshold: float = COSINE_THRESHOLD,
    max_live_duration_sec: float = 30.0,
) -> Dict[str, Any]:
    """Verify scheduled teacher presence via ArcFace512 and compute CHR rules into `dbo.lecture_sessions`."""
    with db_session() as db:
        sess = db.execute(
            text(
                "SELECT ls.session_id, ls.teacher_id, ls.scheduled_start, ls.scheduled_end, "
                "v.venue_code, u.full_name AS teacher_name "
                "FROM dbo.lecture_sessions AS ls "
                "JOIN dbo.venues AS v ON v.venue_id = ls.venue_id "
                "JOIN dbo.users AS u ON u.user_id = ls.teacher_id "
                "WHERE ls.session_id = :sid"
            ),
            {"sid": int(session_id)},
        ).mappings().first()
        if sess is None:
            raise ValueError(f"Lecture session {session_id} not found")

        scheduled_tid = int(sess["teacher_id"])
        venue_code = str(sess["venue_code"])
        sched_start = _fmt_time_str(sess["scheduled_start"])
        sched_end = _fmt_time_str(sess["scheduled_end"])
        start_clock = video_start_clock or sched_start

        enrolled_teachers = _load_enrolled_identities(db, role="teacher")

    classifier = IdentityClassifier(cosine_threshold=cosine_threshold)
    classifier.fit(enrolled_teachers)
    scheduled_enrolled = any(t.user_id == scheduled_tid for t in enrolled_teachers)
    engine = get_face_engine()

    out_dir = OUTPUTS_DIR / f"session_{int(session_id)}"
    out_dir.mkdir(parents=True, exist_ok=True)

    timeline: List[Dict[str, Any]] = []
    evidence_frames: List[str] = []
    wrong_teacher_detected = False
    verified_hits = 0

    with VideoSource(video_source) as vs:
        # Adaptive sampling: 1.0 FPS for short clips (<=180s), 0.2 FPS (every 5s) for medium, 0.1 FPS (every 10s) for 1-hr videos
        if vs.is_live:
            eff_fps = 1.0
            max_dur: Optional[float] = max_live_duration_sec
        elif vs.duration_sec <= 180.0:
            eff_fps = 1.0
            max_dur = None
        elif vs.duration_sec <= 900.0:
            eff_fps = 0.2
            max_dur = None
        else:
            eff_fps = 0.1
            max_dur = None

        last_ts = 0.0
        first_saved = False
        last_verified_frame: Optional[Tuple[float, np.ndarray]] = None

        for _, ts_sec, frame in vs.frames(sample_fps=eff_fps, max_duration_sec=max_dur):
            last_ts = max(last_ts, ts_sec)
            faces = engine.detect_faces(frame)
            verified_here = False
            unverified_cnt = 0

            for face in faces:
                if enrolled_teachers:
                    matched, conf = classifier.predict(face.normed_embedding)
                else:
                    matched, conf = None, 0.0
                if matched is not None:
                    if matched.user_id == scheduled_tid:
                        verified_here = True
                        verified_hits += 1
                        ann = frame.copy()
                        _draw_box_label(ann, face.bbox, f"{matched.full_name} ({conf*100:.0f}%)", COLOR_KNOWN)
                        if not first_saved:
                            rel_first = f"outputs/session_{int(session_id)}/chr_entry.jpg"
                            cv2.imwrite(str(STORAGE_DIR / rel_first), ann)
                            evidence_frames.append(rel_first)
                            first_saved = True
                        last_verified_frame = (ts_sec, ann)
                    else:
                        wrong_teacher_detected = True
                        unverified_cnt += 1
                else:
                    unverified_cnt += 1
                    if not scheduled_enrolled and not first_saved:
                        ann = frame.copy()
                        _draw_box_label(ann, face.bbox, "Unenrolled person", COLOR_SKIPPED)
                        rel_first = f"outputs/session_{int(session_id)}/chr_entry.jpg"
                        cv2.imwrite(str(STORAGE_DIR / rel_first), ann)
                        evidence_frames.append(rel_first)
                        first_saved = True

            # When the scheduled teacher has 0 enrolled photos yet, use provisional face presence
            # so classroom videos still compute timings while flagging scheduled_teacher_not_enrolled.
            effective_present = verified_here if scheduled_enrolled else (unverified_cnt > 0)
            timeline.append(
                {
                    "sec": float(ts_sec),
                    "verified_present": effective_present,
                    "unverified_count": unverified_cnt if scheduled_enrolled else 0,
                }
            )

        clip_dur = max(
            vs.duration_sec if not vs.is_live else last_ts,
            last_ts + (1.0 / eff_fps) if timeline else 1.0,
        )

    if last_verified_frame is not None and verified_hits > 1:
        rel_last = f"outputs/session_{int(session_id)}/chr_last_seen.jpg"
        cv2.imwrite(str(STORAGE_DIR / rel_last), last_verified_frame[1])
        evidence_frames.append(rel_last)

    vision_result = {
        "timeline": timeline,
        "evidence_frames": evidence_frames,
        "diagnostics": {
            "clip_duration_sec": round(float(clip_dur), 2),
            "frames_sampled": len(timeline),
            "verified_frames": verified_hits,
            "scheduled_teacher_enrolled": scheduled_enrolled,
            "wrong_teacher_detected": wrong_teacher_detected,
            "engine": MODEL_NAME,
        },
    }

    report = build_chr_report(
        vision_result=vision_result,
        session_id=int(session_id),
        venue=venue_code,
        scheduled_teacher_id=scheduled_tid,
        scheduled_start=sched_start,
        scheduled_end=sched_end,
        video_start_clock=start_clock,
        sample_fps=eff_fps,
    )
    if not scheduled_enrolled and "scheduled_teacher_not_enrolled" not in report["flags"]:
        report["flags"].append("scheduled_teacher_not_enrolled")

    evidence_payload = {
        "video_start_clock": report["video_start_clock"],
        "active_presence_seconds": report["active_presence_seconds"],
        "entry_observed": report["entry_observed"],
        "exit_observed": report["exit_observed"],
        "flags": report["flags"],
        "evidence_frames": report["evidence_frames"],
        "diagnostics": report["diagnostics"],
    }

    with db_session() as db:
        db.execute(
            text(
                "UPDATE dbo.lecture_sessions "
                "SET held_status = :hs, actual_time_in = :tin, actual_time_out = :tout, "
                "late_in_minutes = :late, early_out_minutes = :early, "
                "teacher_presence_pct = :pct, chr_evidence_json = :ev "
                "WHERE session_id = :sid"
            ),
            {
                "hs": report["held_status"],
                "tin": report["actual_time_in"],
                "tout": report["actual_time_out"],
                "late": report["late_in_minutes"],
                "early": report["early_out_minutes"],
                "pct": report["presence_coverage_pct"],
                "ev": json.dumps(evidence_payload),
                "sid": int(session_id),
            },
        )

    return report


# --------------------------------------------------------------------------- #
# 4. Gate Entry Recognition + Same-Day Bunk Cross-Check -> dbo.student_alerts
# --------------------------------------------------------------------------- #
def run_gate_and_bunk_check(
    video_source: Optional[Union[str, int, Path]] = None,
    camera_id: Optional[int] = None,
    check_date: Optional[date] = None,
    cosine_threshold: float = COSINE_THRESHOLD,
    max_live_duration_sec: float = 15.0,
) -> Dict[str, Any]:
    """Recognize students entering at Gate camera and cross-check same-day Absent classes for bunking."""
    target_date = check_date or date.today()
    SNAPSHOTS_DIR.mkdir(parents=True, exist_ok=True)

    with db_session() as db:
        resolved_cam_id = camera_id
        if resolved_cam_id is None:
            gate_cam = db.execute(
                text(
                    "SELECT TOP 1 c.camera_id FROM dbo.cameras AS c "
                    "JOIN dbo.venues AS v ON v.venue_id = c.venue_id "
                    "WHERE c.is_active = 1 AND (c.position = 'Gate' OR v.venue_type = 'Gate') "
                    "ORDER BY c.camera_id"
                )
            ).scalar_one_or_none()
            if gate_cam is not None:
                resolved_cam_id = int(gate_cam)

        enrolled_students = _load_enrolled_identities(db, role="student")

    gate_entries_created = 0
    matched_students: Dict[int, Dict[str, Any]] = {}

    if video_source is not None and enrolled_students:
        classifier = IdentityClassifier(cosine_threshold=cosine_threshold)
        classifier.fit(enrolled_students)
        engine = get_face_engine()

        with VideoSource(video_source) as vs:
            max_dur = max_live_duration_sec if vs.is_live else None
            for _, _, frame in vs.frames(sample_fps=1.5, max_duration_sec=max_dur):
                faces = engine.detect_faces(frame)
                for face in faces:
                    if not _face_is_sharp(frame, face.bbox):
                        continue
                    matched, conf = classifier.predict(face.normed_embedding)
                    if matched is None:
                        continue
                    prev = matched_students.get(matched.user_id)
                    if prev is None or conf > prev["confidence"]:
                        ann = frame.copy()
                        _draw_box_label(ann, face.bbox, f"{matched.identifier} ({conf*100:.0f}%)", COLOR_KNOWN)
                        matched_students[matched.user_id] = {
                            "student": matched,
                            "confidence": round(float(conf), 4),
                            "frame": ann,
                        }

        if matched_students:
            detected_dt = datetime.combine(target_date, datetime.utcnow().time().replace(microsecond=0))
            with db_session() as db:
                existing_gate_uids = set(
                    int(u)
                    for u in db.execute(
                        text(
                            "SELECT DISTINCT student_id FROM dbo.student_alerts "
                            "WHERE event_type = 'gate_entry' AND student_id IS NOT NULL "
                            "AND CAST(detected_at AS DATE) = :d"
                        ),
                        {"d": target_date},
                    ).scalars().all()
                )

                for uid, hit in matched_students.items():
                    if uid in existing_gate_uids:
                        continue
                    fname = f"gate_u{uid}_{target_date.isoformat()}_{uuid.uuid4().hex[:6]}.jpg"
                    rel_snap = f"snapshots/{fname}"
                    cv2.imwrite(str(STORAGE_DIR / rel_snap), hit["frame"])
                    db.execute(
                        text(
                            "INSERT INTO dbo.student_alerts "
                            "(event_type, student_id, session_id, camera_id, detected_at, confidence, snapshot_path, details, is_resolved) "
                            "VALUES ('gate_entry', :uid, NULL, :cid, :dt, :conf, :snap, :det, 0)"
                        ),
                        {
                            "uid": uid,
                            "cid": resolved_cam_id,
                            "dt": detected_dt,
                            "conf": hit["confidence"],
                            "snap": rel_snap,
                            "det": f"Recognized at campus gate ({hit['student'].identifier})",
                        },
                    )
                    gate_entries_created += 1

    # Cross-check all same-day gate_entry alerts against same-day Absent lecture attendance
    bunk_alerts_created = 0
    with db_session() as db:
        gate_rows = db.execute(
            text(
                "SELECT student_id, MAX(confidence) AS confidence, MAX(snapshot_path) AS snapshot_path, MAX(camera_id) AS camera_id "
                "FROM dbo.student_alerts "
                "WHERE event_type = 'gate_entry' AND student_id IS NOT NULL "
                "AND CAST(detected_at AS DATE) = :d "
                "GROUP BY student_id"
            ),
            {"d": target_date},
        ).mappings().all()

        for gr in gate_rows:
            sid_uid = int(gr["student_id"])
            absent_sessions = db.execute(
                text(
                    "SELECT a.session_id, c.course_code, ls.scheduled_start "
                    "FROM dbo.attendance AS a "
                    "JOIN dbo.lecture_sessions AS ls ON ls.session_id = a.session_id "
                    "JOIN dbo.courses AS c ON c.course_id = ls.course_id "
                    "WHERE a.student_id = :uid AND a.final_status = 'Absent' "
                    "AND ls.session_date = :d AND ls.session_state <> 'Cancelled' "
                    "AND (ls.held_status IS NULL OR ls.held_status <> 'Not Held')"
                ),
                {"uid": sid_uid, "d": target_date},
            ).mappings().all()

            for ab in absent_sessions:
                lect_id = int(ab["session_id"])
                dup = db.execute(
                    text(
                        "SELECT TOP 1 alert_id FROM dbo.student_alerts "
                        "WHERE event_type = 'bunk' AND student_id = :uid AND session_id = :lsid"
                    ),
                    {"uid": sid_uid, "lsid": lect_id},
                ).scalar_one_or_none()
                if dup is not None:
                    continue

                detected_dt = datetime.combine(target_date, datetime.utcnow().time().replace(microsecond=0))
                db.execute(
                    text(
                        "INSERT INTO dbo.student_alerts "
                        "(event_type, student_id, session_id, camera_id, detected_at, confidence, snapshot_path, details, is_resolved) "
                        "VALUES ('bunk', :uid, :lsid, :cid, :dt, :conf, :snap, :det, 0)"
                    ),
                    {
                        "uid": sid_uid,
                        "lsid": lect_id,
                        "cid": gr["camera_id"] if gr["camera_id"] is not None else resolved_cam_id,
                        "dt": detected_dt,
                        "conf": gr["confidence"],
                        "snap": gr["snapshot_path"],
                        "det": f"Seen at campus gate on {target_date.isoformat()} but Absent in {ab['course_code']}",
                    },
                )
                bunk_alerts_created += 1

    return {
        "check_date": target_date.isoformat(),
        "gate_students_matched": len(matched_students),
        "gate_entries_created": gate_entries_created,
        "bunk_alerts_created": bunk_alerts_created,
    }
