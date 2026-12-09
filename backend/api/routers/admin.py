"""Admin router: lookups, users CRUD, 4-photo face enrollment, cameras CRUD, and overview."""
from __future__ import annotations

import io
import json
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..deps import get_current_user, get_db, require_roles
from ..security import hash_password

router = APIRouter(prefix="/api/admin", tags=["admin"])

STORAGE_DIR = Path(__file__).resolve().parents[2] / "storage"
ENROLLMENTS_DIR = STORAGE_DIR / "enrollments"

VALID_ROLES = {"student", "teacher", "admin", "director"}
VALID_CAMERA_POSITIONS = {"front": "Front", "back": "Back", "gate": "Gate"}
DEFAULT_PASSWORD = "Demo@1234"
MAX_ENROLLMENT_PHOTOS = 4


# --------------------------------------------------------------------------- #
# Pydantic schemas
# --------------------------------------------------------------------------- #
class UserCreateRequest(BaseModel):
    role: str = Field(..., min_length=1)
    full_name: str = Field(..., min_length=1)
    email: Optional[str] = None
    password: Optional[str] = None
    employee_no: Optional[str] = None
    arid_no: Optional[str] = None
    department: Optional[str] = None
    discipline: Optional[str] = None
    session_label: Optional[str] = None
    section_id: Optional[int] = None
    section_code: Optional[str] = None
    is_active: bool = True


class UserUpdateRequest(BaseModel):
    role: Optional[str] = None
    full_name: Optional[str] = None
    email: Optional[str] = None
    password: Optional[str] = None
    employee_no: Optional[str] = None
    arid_no: Optional[str] = None
    department: Optional[str] = None
    discipline: Optional[str] = None
    session_label: Optional[str] = None
    section_id: Optional[int] = None
    section_code: Optional[str] = None
    is_active: Optional[bool] = None


class UserStatusRequest(BaseModel):
    is_active: Optional[bool] = None


class CameraCreateRequest(BaseModel):
    venue_id: Optional[int] = None
    venue_code: Optional[str] = None
    position: str = Field(..., min_length=1)
    stream_url: Optional[str] = None
    roi_json: Optional[Union[str, Dict[str, Any]]] = None
    zone_polygons_json: Optional[Union[str, Dict[str, Any]]] = None
    is_active: bool = True


class CameraUpdateRequest(BaseModel):
    venue_id: Optional[int] = None
    venue_code: Optional[str] = None
    position: Optional[str] = None
    stream_url: Optional[str] = None
    roi_json: Optional[Union[str, Dict[str, Any]]] = None
    zone_polygons_json: Optional[Union[str, Dict[str, Any]]] = None
    is_active: Optional[bool] = None


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _clean(val: Optional[str]) -> Optional[str]:
    if val is None:
        return None
    s = val.strip()
    return s if s else None


def _normalize_json_field(val: Optional[Union[str, Dict[str, Any]]], field_name: str) -> Optional[str]:
    if val is None:
        return None
    if isinstance(val, dict):
        return json.dumps(val)
    s = val.strip()
    if not s:
        return None
    try:
        json.loads(s)
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{field_name} must be valid JSON",
        ) from exc
    return s


def _normalize_position(raw: str) -> str:
    norm = VALID_CAMERA_POSITIONS.get(raw.strip().lower())
    if not norm:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Camera position must be one of: Front, Back, Gate",
        )
    return norm


def _resolve_section_id(db: Session, section_id: Optional[int], section_code: Optional[str]) -> Optional[int]:
    if section_id is not None:
        exists = db.execute(
            text("SELECT section_id FROM dbo.sections WHERE section_id = :sid"),
            {"sid": section_id},
        ).scalar_one_or_none()
        if exists is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Section not found")
        return int(exists)
    code = _clean(section_code)
    if code:
        sid = db.execute(
            text("SELECT section_id FROM dbo.sections WHERE LOWER(section_code) = :c"),
            {"c": code.lower()},
        ).scalar_one_or_none()
        if sid is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Section '{code}' not found")
        return int(sid)
    return None


def _resolve_venue_id(db: Session, venue_id: Optional[int], venue_code: Optional[str]) -> int:
    if venue_id is not None:
        exists = db.execute(
            text("SELECT venue_id FROM dbo.venues WHERE venue_id = :vid"),
            {"vid": venue_id},
        ).scalar_one_or_none()
        if exists is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Venue not found")
        return int(exists)
    code = _clean(venue_code)
    if code:
        vid = db.execute(
            text("SELECT venue_id FROM dbo.venues WHERE LOWER(venue_code) = :c"),
            {"c": code.lower()},
        ).scalar_one_or_none()
        if vid is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Venue '{code}' not found")
        return int(vid)
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="venue_id or venue_code is required")


def _check_user_duplicates(
    db: Session,
    email: Optional[str],
    arid_no: Optional[str],
    employee_no: Optional[str],
    exclude_user_id: Optional[int] = None,
) -> None:
    excl = " AND user_id <> :excl" if exclude_user_id is not None else ""
    for col, label, val in [
        ("email", "Email", email),
        ("arid_no", "ARID No.", arid_no),
        ("employee_no", "Employee No.", employee_no),
    ]:
        if not val:
            continue
        params: Dict[str, Any] = {"v": val.lower()}
        if exclude_user_id is not None:
            params["excl"] = exclude_user_id
        dup = db.execute(
            text(f"SELECT TOP 1 user_id FROM dbo.users WHERE LOWER({col}) = :v{excl}"),
            params,
        ).scalar_one_or_none()
        if dup is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"{label} '{val}' is already in use",
            )


def _fetch_teacher_courses_map(db: Session, teacher_ids: List[int]) -> Dict[int, List[str]]:
    if not teacher_ids:
        return {}
    rows = db.execute(
        text(
            "SELECT DISTINCT ts.teacher_id, c.course_code "
            "FROM dbo.timetable_slots AS ts "
            "JOIN dbo.courses AS c ON c.course_id = ts.course_id "
            "WHERE ts.is_active = 1 ORDER BY c.course_code"
        )
    ).mappings().all()
    id_set = set(teacher_ids)
    result: Dict[int, List[str]] = {tid: [] for tid in teacher_ids}
    for r in rows:
        tid = int(r["teacher_id"])
        if tid in id_set:
            result[tid].append(r["course_code"])
    return result


def _fetch_user_detail(db: Session, user_id: int) -> Optional[Dict[str, Any]]:
    row = db.execute(
        text(
            "SELECT u.user_id, u.role, u.full_name, u.email, u.employee_no, u.arid_no, "
            "u.department, u.discipline, u.session_label, u.section_id, s.section_code, "
            "u.is_active, u.push_enabled, u.created_at, "
            "(SELECT COUNT(*) FROM dbo.face_embeddings fe WHERE fe.user_id = u.user_id) AS enrolled_photos_count "
            "FROM dbo.users AS u "
            "LEFT JOIN dbo.sections AS s ON s.section_id = u.section_id "
            "WHERE u.user_id = :uid"
        ),
        {"uid": user_id},
    ).mappings().first()
    if row is None:
        return None
    courses_map = _fetch_teacher_courses_map(db, [user_id]) if row["role"] == "teacher" else {}
    return _serialize_user(dict(row), courses_map.get(user_id, []))


def _serialize_user(row: Dict[str, Any], courses: List[str]) -> Dict[str, Any]:
    created = row.get("created_at")
    return {
        "user_id": int(row["user_id"]),
        "role": row["role"],
        "full_name": row["full_name"],
        "email": row["email"],
        "employee_no": row["employee_no"],
        "arid_no": row["arid_no"],
        "department": row["department"],
        "discipline": row["discipline"],
        "session_label": row["session_label"],
        "section_id": row["section_id"],
        "section_code": row["section_code"],
        "is_active": bool(row["is_active"]),
        "push_enabled": bool(row["push_enabled"]),
        "enrolled_photos_count": int(row.get("enrolled_photos_count") or 0),
        "courses": courses,
        "created_at": created.isoformat() if hasattr(created, "isoformat") else created,
    }


def _fetch_camera_detail(db: Session, camera_id: int) -> Optional[Dict[str, Any]]:
    row = db.execute(
        text(
            "SELECT c.camera_id, c.venue_id, v.venue_code, v.venue_type, c.position, "
            "c.stream_url, c.roi_json, c.zone_polygons_json, c.is_active "
            "FROM dbo.cameras AS c "
            "JOIN dbo.venues AS v ON v.venue_id = c.venue_id "
            "WHERE c.camera_id = :cid"
        ),
        {"cid": camera_id},
    ).mappings().first()
    if row is None:
        return None
    d = dict(row)
    d["camera_id"] = int(d["camera_id"])
    d["venue_id"] = int(d["venue_id"])
    d["is_active"] = bool(d["is_active"])
    return d


# --------------------------------------------------------------------------- #
# Lookups (any authenticated user)
# --------------------------------------------------------------------------- #
@router.get("/sections")
def list_sections(
    _user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    rows = db.execute(
        text(
            "SELECT section_id, section_code, discipline, session_label, is_active "
            "FROM dbo.sections ORDER BY section_code"
        )
    ).mappings().all()
    return [
        {
            "section_id": int(r["section_id"]),
            "section_code": r["section_code"],
            "discipline": r["discipline"],
            "session_label": r["session_label"],
            "is_active": bool(r["is_active"]),
        }
        for r in rows
    ]


@router.get("/courses")
def list_courses(
    _user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    rows = db.execute(
        text(
            "SELECT course_id, course_code, short_name, course_name, department, is_active "
            "FROM dbo.courses ORDER BY course_code"
        )
    ).mappings().all()
    return [
        {
            "course_id": int(r["course_id"]),
            "course_code": r["course_code"],
            "short_name": r["short_name"],
            "course_name": r["course_name"],
            "department": r["department"],
            "is_active": bool(r["is_active"]),
        }
        for r in rows
    ]


@router.get("/venues")
def list_venues(
    _user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    rows = db.execute(
        text(
            "SELECT venue_id, venue_code, venue_type, is_active "
            "FROM dbo.venues ORDER BY venue_code"
        )
    ).mappings().all()
    return [
        {
            "venue_id": int(r["venue_id"]),
            "venue_code": r["venue_code"],
            "venue_type": r["venue_type"],
            "is_active": bool(r["is_active"]),
        }
        for r in rows
    ]


# --------------------------------------------------------------------------- #
# Users CRUD (admin only)
# --------------------------------------------------------------------------- #
@router.get("/users")
def list_users(
    role: Optional[str] = Query(default=None),
    section_id: Optional[int] = Query(default=None),
    search: Optional[str] = Query(default=None),
    is_active: Optional[bool] = Query(default=None),
    _admin: Dict[str, Any] = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    clauses: List[str] = []
    params: Dict[str, Any] = {}

    if role is not None and role.strip():
        clauses.append("LOWER(u.role) = :role")
        params["role"] = role.strip().lower()
    if section_id is not None:
        clauses.append("u.section_id = :section_id")
        params["section_id"] = section_id
    if is_active is not None:
        clauses.append("u.is_active = :is_active")
        params["is_active"] = 1 if is_active else 0
    if search is not None and search.strip():
        clauses.append(
            "(LOWER(u.full_name) LIKE :q OR LOWER(ISNULL(u.email, '')) LIKE :q "
            "OR LOWER(ISNULL(u.arid_no, '')) LIKE :q OR LOWER(ISNULL(u.employee_no, '')) LIKE :q)"
        )
        params["q"] = f"%{search.strip().lower()}%"

    where_sql = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = db.execute(
        text(
            "SELECT u.user_id, u.role, u.full_name, u.email, u.employee_no, u.arid_no, "
            "u.department, u.discipline, u.session_label, u.section_id, s.section_code, "
            "u.is_active, u.push_enabled, u.created_at, "
            "(SELECT COUNT(*) FROM dbo.face_embeddings fe WHERE fe.user_id = u.user_id) AS enrolled_photos_count "
            "FROM dbo.users AS u "
            "LEFT JOIN dbo.sections AS s ON s.section_id = u.section_id"
            + where_sql
            + " ORDER BY u.role, u.full_name"
        ),
        params,
    ).mappings().all()

    teacher_ids = [int(r["user_id"]) for r in rows if r["role"] == "teacher"]
    courses_map = _fetch_teacher_courses_map(db, teacher_ids)
    return [_serialize_user(dict(r), courses_map.get(int(r["user_id"]), [])) for r in rows]


@router.post("/users", status_code=status.HTTP_201_CREATED)
def create_user(
    body: UserCreateRequest,
    _admin: Dict[str, Any] = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    role = body.role.strip().lower()
    if role not in VALID_ROLES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Role must be one of: {', '.join(sorted(VALID_ROLES))}",
        )

    full_name = body.full_name.strip()
    if not full_name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="full_name is required")

    email = _clean(body.email)
    arid_no = _clean(body.arid_no)
    employee_no = _clean(body.employee_no)
    if arid_no:
        arid_no = arid_no.upper()
    if employee_no:
        employee_no = employee_no.upper()

    if not any([email, arid_no, employee_no]):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one of email, arid_no, or employee_no is required",
        )

    _check_user_duplicates(db, email=email, arid_no=arid_no, employee_no=employee_no)
    section_id = _resolve_section_id(db, body.section_id, body.section_code)

    raw_pw = (body.password or "").strip() or DEFAULT_PASSWORD
    pw_hash = hash_password(raw_pw)

    new_id = db.execute(
        text(
            "INSERT INTO dbo.users "
            "(role, full_name, email, password_hash, employee_no, arid_no, department, "
            "discipline, session_label, section_id, is_active, push_enabled) "
            "OUTPUT INSERTED.user_id "
            "VALUES (:role, :full_name, :email, :password_hash, :employee_no, :arid_no, "
            ":department, :discipline, :session_label, :section_id, :is_active, 1)"
        ),
        {
            "role": role,
            "full_name": full_name,
            "email": email,
            "password_hash": pw_hash,
            "employee_no": employee_no,
            "arid_no": arid_no,
            "department": _clean(body.department),
            "discipline": _clean(body.discipline),
            "session_label": _clean(body.session_label),
            "section_id": section_id,
            "is_active": 1 if body.is_active else 0,
        },
    ).scalar_one()
    db.commit()
    return _fetch_user_detail(db, int(new_id))  # type: ignore[return-value]


@router.put("/users/{user_id}")
def update_user(
    user_id: int,
    body: UserUpdateRequest,
    _admin: Dict[str, Any] = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    existing = db.execute(
        text("SELECT * FROM dbo.users WHERE user_id = :uid"),
        {"uid": user_id},
    ).mappings().first()
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    data = body.model_dump(exclude_unset=True)
    role = existing["role"]
    if "role" in data and data["role"] is not None:
        role = data["role"].strip().lower()
        if role not in VALID_ROLES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Role must be one of: {', '.join(sorted(VALID_ROLES))}",
            )

    full_name = existing["full_name"]
    if "full_name" in data and data["full_name"] is not None:
        full_name = data["full_name"].strip()
        if not full_name:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="full_name cannot be empty")

    email = _clean(data["email"]) if "email" in data else existing["email"]
    arid_no = _clean(data["arid_no"]) if "arid_no" in data else existing["arid_no"]
    employee_no = _clean(data["employee_no"]) if "employee_no" in data else existing["employee_no"]
    if arid_no:
        arid_no = arid_no.upper()
    if employee_no:
        employee_no = employee_no.upper()

    _check_user_duplicates(db, email=email, arid_no=arid_no, employee_no=employee_no, exclude_user_id=user_id)

    section_id = existing["section_id"]
    if "section_id" in data or "section_code" in data:
        if data.get("section_id") is None and not _clean(data.get("section_code")):
            section_id = None
        else:
            section_id = _resolve_section_id(db, data.get("section_id"), data.get("section_code"))

    department = _clean(data["department"]) if "department" in data else existing["department"]
    discipline = _clean(data["discipline"]) if "discipline" in data else existing["discipline"]
    session_label = _clean(data["session_label"]) if "session_label" in data else existing["session_label"]
    is_active = (1 if data["is_active"] else 0) if ("is_active" in data and data["is_active"] is not None) else existing["is_active"]

    params: Dict[str, Any] = {
        "uid": user_id,
        "role": role,
        "full_name": full_name,
        "email": email,
        "employee_no": employee_no,
        "arid_no": arid_no,
        "department": department,
        "discipline": discipline,
        "session_label": session_label,
        "section_id": section_id,
        "is_active": is_active,
    }
    pw_clause = ""
    new_pw = _clean(data.get("password")) if "password" in data else None
    if new_pw:
        pw_clause = ", password_hash = :password_hash"
        params["password_hash"] = hash_password(new_pw)

    db.execute(
        text(
            "UPDATE dbo.users SET role = :role, full_name = :full_name, email = :email, "
            "employee_no = :employee_no, arid_no = :arid_no, department = :department, "
            "discipline = :discipline, session_label = :session_label, section_id = :section_id, "
            f"is_active = :is_active{pw_clause} WHERE user_id = :uid"
        ),
        params,
    )
    db.commit()
    return _fetch_user_detail(db, user_id)  # type: ignore[return-value]


@router.patch("/users/{user_id}/status")
def toggle_user_status(
    user_id: int,
    body: Optional[UserStatusRequest] = None,
    _admin: Dict[str, Any] = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    current = db.execute(
        text("SELECT is_active FROM dbo.users WHERE user_id = :uid"),
        {"uid": user_id},
    ).scalar_one_or_none()
    if current is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    if body is not None and body.is_active is not None:
        next_active = 1 if body.is_active else 0
    else:
        next_active = 0 if current else 1

    db.execute(
        text("UPDATE dbo.users SET is_active = :a WHERE user_id = :uid"),
        {"a": next_active, "uid": user_id},
    )
    db.commit()
    return _fetch_user_detail(db, user_id)  # type: ignore[return-value]


# --------------------------------------------------------------------------- #
# 4-Photo Face Enrollment Upload (admin only)
# --------------------------------------------------------------------------- #
@router.post("/users/{user_id}/photos")
def upload_user_photos(
    user_id: int,
    files: List[UploadFile] = File(...),
    _admin: Dict[str, Any] = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    exists = db.execute(
        text("SELECT user_id FROM dbo.users WHERE user_id = :uid"),
        {"uid": user_id},
    ).scalar_one_or_none()
    if exists is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    if not files or len(files) > MAX_ENROLLMENT_PHOTOS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Upload between 1 and {MAX_ENROLLMENT_PHOTOS} image files",
        )

    user_dir = ENROLLMENTS_DIR / str(user_id)
    user_dir.mkdir(parents=True, exist_ok=True)

    saved: List[Dict[str, Any]] = []
    for idx, up in enumerate(files, start=1):
        raw = up.file.read()
        if not raw:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"File #{idx} ({up.filename or 'unnamed'}) is empty",
            )
        try:
            img = Image.open(io.BytesIO(raw))
            img = img.convert("RGB")
        except (UnidentifiedImageError, OSError) as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"File #{idx} ({up.filename or 'unnamed'}) is not a valid image",
            ) from exc

        out_path = user_dir / f"photo_{idx}.jpg"
        img.save(out_path, format="JPEG", quality=92)
        rel_path = f"enrollments/{user_id}/photo_{idx}.jpg"

        existing_emb = db.execute(
            text("SELECT embedding_id FROM dbo.face_embeddings WHERE user_id = :uid AND photo_no = :pno"),
            {"uid": user_id, "pno": idx},
        ).scalar_one_or_none()

        if existing_emb is None:
            db.execute(
                text(
                    "INSERT INTO dbo.face_embeddings "
                    "(user_id, photo_no, photo_path, embedding_bytes, flipped_embedding_bytes, model_name) "
                    "VALUES (:uid, :pno, :path, NULL, NULL, 'ArcFace512')"
                ),
                {"uid": user_id, "pno": idx, "path": rel_path},
            )
        else:
            db.execute(
                text(
                    "UPDATE dbo.face_embeddings "
                    "SET photo_path = :path, embedding_bytes = NULL, flipped_embedding_bytes = NULL, "
                    "model_name = 'ArcFace512', created_at = SYSUTCDATETIME() "
                    "WHERE embedding_id = :eid"
                ),
                {"path": rel_path, "eid": int(existing_emb)},
            )

        saved.append(
            {
                "photo_no": idx,
                "photo_path": rel_path,
                "url": f"/media/{rel_path}",
                "has_embedding": False,
            }
        )

    db.commit()

    # Non-blocking background ArcFace512 embedding extraction so has_embedding turns true automatically
    from backend.cv.worker import get_ai_worker

    job = get_ai_worker().enqueue_extract_embeddings(user_id)
    return {"user_id": user_id, "uploaded": len(saved), "photos": saved, "embedding_job_id": job["job_id"]}


@router.get("/users/{user_id}/photos")
def get_user_photos(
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

    rows = db.execute(
        text(
            "SELECT embedding_id, photo_no, photo_path, "
            "CASE WHEN embedding_bytes IS NOT NULL THEN 1 ELSE 0 END AS has_embedding, "
            "model_name, created_at "
            "FROM dbo.face_embeddings WHERE user_id = :uid ORDER BY photo_no"
        ),
        {"uid": user_id},
    ).mappings().all()

    photos = []
    for r in rows:
        rel = (r["photo_path"] or "").lstrip("/")
        photos.append(
            {
                "embedding_id": int(r["embedding_id"]),
                "photo_no": int(r["photo_no"]),
                "photo_path": rel,
                "url": f"/media/{rel}" if rel else None,
                "has_embedding": bool(r["has_embedding"]),
                "model_name": r["model_name"],
                "created_at": r["created_at"].isoformat() if hasattr(r["created_at"], "isoformat") else r["created_at"],
            }
        )
    return {"user_id": user_id, "photos": photos}


# --------------------------------------------------------------------------- #
# Cameras CRUD (authenticated read, admin write)
# --------------------------------------------------------------------------- #
@router.get("/cameras")
def list_cameras(
    _user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    rows = db.execute(
        text(
            "SELECT c.camera_id, c.venue_id, v.venue_code, v.venue_type, c.position, "
            "c.stream_url, c.roi_json, c.zone_polygons_json, c.is_active "
            "FROM dbo.cameras AS c "
            "JOIN dbo.venues AS v ON v.venue_id = c.venue_id "
            "ORDER BY v.venue_code, c.position"
        )
    ).mappings().all()
    return [
        {
            "camera_id": int(r["camera_id"]),
            "venue_id": int(r["venue_id"]),
            "venue_code": r["venue_code"],
            "venue_type": r["venue_type"],
            "position": r["position"],
            "stream_url": r["stream_url"],
            "roi_json": r["roi_json"],
            "zone_polygons_json": r["zone_polygons_json"],
            "is_active": bool(r["is_active"]),
        }
        for r in rows
    ]


@router.post("/cameras", status_code=status.HTTP_201_CREATED)
def create_camera(
    body: CameraCreateRequest,
    _admin: Dict[str, Any] = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    venue_id = _resolve_venue_id(db, body.venue_id, body.venue_code)
    position = _normalize_position(body.position)
    roi_json = _normalize_json_field(body.roi_json, "roi_json")
    zone_polygons_json = _normalize_json_field(body.zone_polygons_json, "zone_polygons_json")

    if body.is_active:
        dup = db.execute(
            text(
                "SELECT TOP 1 camera_id FROM dbo.cameras "
                "WHERE venue_id = :vid AND LOWER(position) = :pos AND is_active = 1"
            ),
            {"vid": venue_id, "pos": position.lower()},
        ).scalar_one_or_none()
        if dup is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"An active {position} camera already exists for this venue",
            )

    new_id = db.execute(
        text(
            "INSERT INTO dbo.cameras (venue_id, position, stream_url, roi_json, zone_polygons_json, is_active) "
            "OUTPUT INSERTED.camera_id "
            "VALUES (:vid, :pos, :url, :roi, :zones, :active)"
        ),
        {
            "vid": venue_id,
            "pos": position,
            "url": _clean(body.stream_url),
            "roi": roi_json,
            "zones": zone_polygons_json,
            "active": 1 if body.is_active else 0,
        },
    ).scalar_one()
    db.commit()
    return _fetch_camera_detail(db, int(new_id))  # type: ignore[return-value]


@router.put("/cameras/{camera_id}")
def update_camera(
    camera_id: int,
    body: CameraUpdateRequest,
    _admin: Dict[str, Any] = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    existing = db.execute(
        text("SELECT * FROM dbo.cameras WHERE camera_id = :cid"),
        {"cid": camera_id},
    ).mappings().first()
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")

    data = body.model_dump(exclude_unset=True)
    if "venue_id" in data or "venue_code" in data:
        venue_id = _resolve_venue_id(db, data.get("venue_id"), data.get("venue_code"))
    else:
        venue_id = int(existing["venue_id"])

    position = _normalize_position(data["position"]) if ("position" in data and data["position"] is not None) else existing["position"]
    stream_url = _clean(data["stream_url"]) if "stream_url" in data else existing["stream_url"]
    roi_json = _normalize_json_field(data["roi_json"], "roi_json") if "roi_json" in data else existing["roi_json"]
    zone_polygons_json = (
        _normalize_json_field(data["zone_polygons_json"], "zone_polygons_json")
        if "zone_polygons_json" in data
        else existing["zone_polygons_json"]
    )
    is_active = bool(data["is_active"]) if ("is_active" in data and data["is_active"] is not None) else bool(existing["is_active"])

    if is_active:
        dup = db.execute(
            text(
                "SELECT TOP 1 camera_id FROM dbo.cameras "
                "WHERE venue_id = :vid AND LOWER(position) = :pos AND is_active = 1 AND camera_id <> :cid"
            ),
            {"vid": venue_id, "pos": position.lower(), "cid": camera_id},
        ).scalar_one_or_none()
        if dup is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"An active {position} camera already exists for this venue",
            )

    db.execute(
        text(
            "UPDATE dbo.cameras SET venue_id = :vid, position = :pos, stream_url = :url, "
            "roi_json = :roi, zone_polygons_json = :zones, is_active = :active "
            "WHERE camera_id = :cid"
        ),
        {
            "vid": venue_id,
            "pos": position,
            "url": stream_url,
            "roi": roi_json,
            "zones": zone_polygons_json,
            "active": 1 if is_active else 0,
            "cid": camera_id,
        },
    )
    db.commit()
    return _fetch_camera_detail(db, camera_id)  # type: ignore[return-value]


@router.delete("/cameras/{camera_id}")
def delete_camera(
    camera_id: int,
    _admin: Dict[str, Any] = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    exists = db.execute(
        text("SELECT camera_id FROM dbo.cameras WHERE camera_id = :cid"),
        {"cid": camera_id},
    ).scalar_one_or_none()
    if exists is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")

    # Detach nullable references on historical captures/alerts so delete succeeds cleanly.
    db.execute(text("UPDATE dbo.session_captures SET camera_id = NULL WHERE camera_id = :cid"), {"cid": camera_id})
    db.execute(text("UPDATE dbo.student_alerts SET camera_id = NULL WHERE camera_id = :cid"), {"cid": camera_id})
    db.execute(text("DELETE FROM dbo.cameras WHERE camera_id = :cid"), {"cid": camera_id})
    db.commit()
    return {"deleted": True, "camera_id": camera_id}


# --------------------------------------------------------------------------- #
# Admin Overview (admin only)
# --------------------------------------------------------------------------- #
@router.get("/overview")
def admin_overview(
    _admin: Dict[str, Any] = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> Dict[str, int]:
    today = date.today()
    total_students = db.execute(
        text("SELECT COUNT(*) FROM dbo.users WHERE role = 'student' AND is_active = 1")
    ).scalar_one()
    total_teachers = db.execute(
        text("SELECT COUNT(*) FROM dbo.users WHERE role = 'teacher' AND is_active = 1")
    ).scalar_one()
    total_cameras = db.execute(
        text("SELECT COUNT(*) FROM dbo.cameras WHERE is_active = 1")
    ).scalar_one()
    today_classes = db.execute(
        text(
            "SELECT COUNT(*) FROM dbo.lecture_sessions "
            "WHERE session_date = :today AND session_state <> 'Cancelled'"
        ),
        {"today": today},
    ).scalar_one()
    pending_disputes = db.execute(
        text("SELECT COUNT(*) FROM dbo.disputes WHERE status = 'pending'")
    ).scalar_one()

    return {
        "total_students": int(total_students),
        "total_teachers": int(total_teachers),
        "total_cameras": int(total_cameras),
        "today_classes": int(today_classes),
        "pending_disputes": int(pending_disputes),
    }
