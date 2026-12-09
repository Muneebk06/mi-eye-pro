"""MEye-Pro FastAPI server.

Run from the repo root:
    uvicorn backend.api.main:app --port 8000

Handlers are plain `def` (pyodbc is synchronous); FastAPI runs them in a thread pool.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from .config import settings
from .db import engine
from .routers import admin, ai, attendance, auth, disputes, notifications, reports, schedule, timetable

STORAGE_DIR = Path(__file__).resolve().parents[1] / "storage"
STORAGE_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="MEye-Pro API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Evidence / enrollment / snapshot media (enrollments, captures, disputes, videos, snapshots, outputs)
app.mount("/media", StaticFiles(directory=str(STORAGE_DIR)), name="media")

app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(timetable.router)
app.include_router(attendance.router)
app.include_router(disputes.router)
app.include_router(schedule.router)
app.include_router(reports.router)
app.include_router(notifications.router)
app.include_router(ai.router)


@app.get("/api/health")
def health() -> Dict[str, Any]:
    try:
        with engine.connect() as conn:
            db_name = conn.execute(text("SELECT DB_NAME()")).scalar_one()
            tables = conn.execute(text("SELECT COUNT(*) FROM sys.tables WHERE is_ms_shipped = 0")).scalar_one()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Database unavailable: {type(exc).__name__}") from exc
    return {"status": "ok", "server": settings.db_server, "database": db_name, "tables": int(tables)}
