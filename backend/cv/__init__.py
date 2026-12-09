"""Unified CV package for MI-EYE Pro (Option B: ONNXRuntime ArcFace512 + PyTorch YOLO11)."""
from .activity_engine import run_student_activity, run_teacher_tracking
from .face_engine import (
    FaceEngine,
    bytes_to_embedding,
    embedding_to_bytes,
    extract_and_save_user_embeddings,
    get_face_engine,
    run_gate_and_bunk_check,
    run_student_attendance,
    run_teacher_chr,
)
from .sitting_classifier import SittingClassifier
from .video_source import LiveStreamReader, RuntimeProfile, VideoSource, get_runtime_profile
from .worker import AIWorkerManager, LiveCameraSession, get_ai_worker

__all__ = [
    "AIWorkerManager",
    "FaceEngine",
    "LiveCameraSession",
    "LiveStreamReader",
    "RuntimeProfile",
    "SittingClassifier",
    "VideoSource",
    "bytes_to_embedding",
    "embedding_to_bytes",
    "extract_and_save_user_embeddings",
    "get_ai_worker",
    "get_face_engine",
    "get_runtime_profile",
    "run_gate_and_bunk_check",
    "run_student_activity",
    "run_student_attendance",
    "run_teacher_chr",
    "run_teacher_tracking",
]
