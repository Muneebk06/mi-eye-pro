"""Unified video ingestion (MP4 / RTSP / Webcam) and GPU/CPU hardware auto-tiering.

Adapts Nehal's VideoIngestor & GPU tiering for the unified 2-engine CV server:
- Uploaded video files (.mp4, .avi, .mkv, .mov): sequential sampled iteration AND
  exact N-capture sharpest-frame sampling (for 10-capture student attendance).
- Live RTSP streams (rtsp://...) and Webcams (0 / "0"): threaded latest-frame reader
  with automatic reconnect so OpenCV's internal buffer never builds latency lag.
"""
from __future__ import annotations

import logging
import os
import sys
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, Generator, List, Optional, Tuple, Union

import cv2
import numpy as np

logger = logging.getLogger("backend.cv.video_source")

REPO_ROOT = Path(__file__).resolve().parents[2]
BOTSORT_CFG = REPO_ROOT / "Nehal_module" / "tracker_config" / "botsort_custom.yaml"
BYTETRACK_CFG = REPO_ROOT / "Nehal_module" / "tracker_config" / "bytetrack_custom.yaml"


def ensure_windows_cuda_dlls() -> None:
    """Expose Conda and PyTorch CUDA/cuDNN DLL folders on Windows so ONNXRuntime-GPU finds them."""
    if sys.platform != "win32":
        return
    candidate_dirs: List[Path] = [Path(sys.prefix) / "Library" / "bin"]
    try:
        import torch

        torch_lib = Path(torch.__file__).resolve().parent / "lib"
        if torch_lib.is_dir():
            candidate_dirs.append(torch_lib)
    except Exception:
        pass

    current_path = os.environ.get("PATH", "")
    for dll_dir in candidate_dirs:
        if dll_dir.is_dir():
            dir_str = str(dll_dir)
            if dir_str not in current_path:
                os.environ["PATH"] = dir_str + os.pathsep + os.environ.get("PATH", "")
            if hasattr(os, "add_dll_directory"):
                try:
                    os.add_dll_directory(dir_str)
                except OSError:
                    pass


@dataclass
class RuntimeProfile:
    tier: int
    gpu_name: str
    vram_gb: float
    has_tensor_cores: bool
    device: str
    use_fp16: bool
    phone_imgsz: int
    pose_imgsz: int
    sample_fps: float
    tracker_config: str
    onnx_providers: List[str]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def get_runtime_profile() -> RuntimeProfile:
    """Inspect CUDA VRAM and ONNXRuntime providers to return safe runtime parameters."""
    ensure_windows_cuda_dlls()

    tier = 3
    gpu_name = "CPU"
    vram_gb = 0.0
    has_tensor_cores = False
    device = "cpu"

    try:
        import torch

        if torch.cuda.is_available():
            props = torch.cuda.get_device_properties(0)
            gpu_name = props.name
            vram_bytes = getattr(props, "total_memory", None) or getattr(props, "total_mem", 0)
            vram_gb = round(float(vram_bytes) / (1024 ** 3), 2)
            cc = (props.major, props.minor)
            upper_name = gpu_name.upper()
            has_tensor_cores = cc >= (7, 0) and any(
                tag in upper_name for tag in ("RTX", "T4", "A100", "A10", "H100", "L4", "L40", "QUADRO RTX")
            )
            device = "0"
            if vram_gb >= 11.5:
                tier = 1
            elif vram_gb >= 4.0:
                tier = 2
            else:
                tier = 3
    except Exception as exc:
        logger.warning("PyTorch CUDA probe fell back to CPU: %s", exc)

    onnx_providers = ["CPUExecutionProvider"]
    try:
        import onnxruntime as ort

        avail = ort.get_available_providers()
        if "CUDAExecutionProvider" in avail and device != "cpu":
            onnx_providers = ["CUDAExecutionProvider", "CPUExecutionProvider"]
    except Exception:
        pass

    if tier == 1:
        phone_imgsz = 1280
        pose_imgsz = 640
        sample_fps = 4.0
        use_fp16 = has_tensor_cores
        tracker_cfg = str(BOTSORT_CFG) if BOTSORT_CFG.is_file() else "botsort.yaml"
    elif tier == 2:
        phone_imgsz = 960
        pose_imgsz = 640
        sample_fps = 2.5
        use_fp16 = has_tensor_cores
        tracker_cfg = str(BOTSORT_CFG) if BOTSORT_CFG.is_file() else "botsort.yaml"
    else:
        phone_imgsz = 640
        pose_imgsz = 640
        sample_fps = 1.5
        use_fp16 = False
        tracker_cfg = str(BYTETRACK_CFG) if BYTETRACK_CFG.is_file() else "bytetrack.yaml"

    return RuntimeProfile(
        tier=tier,
        gpu_name=gpu_name,
        vram_gb=vram_gb,
        has_tensor_cores=has_tensor_cores,
        device=device,
        use_fp16=use_fp16,
        phone_imgsz=phone_imgsz,
        pose_imgsz=pose_imgsz,
        sample_fps=sample_fps,
        tracker_config=tracker_cfg,
        onnx_providers=onnx_providers,
    )


def normalize_source(source: Union[str, int, Path]) -> Tuple[Union[str, int], bool]:
    """Return `(opencv_source, is_live)`.

    `is_live` is True for webcam integer indices (`0`, `"0"`) and network streams (`rtsp://`, `rtmp://`, `http://`).
    """
    if isinstance(source, Path):
        return str(source), False
    if isinstance(source, int):
        return source, True
    s = str(source).strip()
    if s.isdigit():
        return int(s), True
    lower = s.lower()
    if lower.startswith(("rtsp://", "rtsps://", "rtmp://", "http://", "https://")):
        return s, True
    return s, False


def frame_sharpness(frame: np.ndarray) -> float:
    """Compute Laplacian variance sharpness of a BGR frame."""
    if frame is None or frame.size == 0:
        return 0.0
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


class LiveStreamReader:
    """Threaded latest-frame grabber for RTSP cameras and webcams with auto-reconnect.

    Continuously drains the capture socket so `.read_latest()` always returns the most
    recent frame without accumulating multi-second RTSP decoder lag.
    """

    def __init__(
        self,
        source: Union[str, int],
        reconnect_delay_sec: float = 1.5,
        max_reconnects: int = 8,
    ) -> None:
        self.source = source
        self.reconnect_delay_sec = reconnect_delay_sec
        self.max_reconnects = max_reconnects

        self._cap: Optional[cv2.VideoCapture] = None
        self._lock = threading.Lock()
        self._latest_frame: Optional[np.ndarray] = None
        self._latest_ts: float = 0.0
        self._frame_seq: int = 0
        self._stopped = threading.Event()
        self._connected = threading.Event()
        self._failed = False

        self.width: int = 0
        self.height: int = 0
        self.source_fps: float = 25.0

        self._thread = threading.Thread(target=self._worker, name="LiveStreamReader", daemon=True)

    def start(self, startup_timeout_sec: float = 8.0) -> "LiveStreamReader":
        self._thread.start()
        if not self._connected.wait(timeout=startup_timeout_sec) or self._failed:
            self.stop()
            raise IOError(f"Could not connect to live video source: {self.source!r}")
        return self

    def _open_capture(self) -> Optional[cv2.VideoCapture]:
        if isinstance(self.source, str) and self.source.lower().startswith("rtsp"):
            os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp|stimeout;5000000")
        cap = cv2.VideoCapture(self.source)
        if not cap.isOpened():
            cap.release()
            return None
        try:
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        except Exception:
            pass
        fps = cap.get(cv2.CAP_PROP_FPS)
        self.source_fps = float(fps) if fps and 1.0 <= fps <= 120.0 else 25.0
        self.width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        self.height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        return cap

    def _worker(self) -> None:
        reconnects = 0
        while not self._stopped.is_set():
            if self._cap is None:
                self._cap = self._open_capture()
                if self._cap is None:
                    reconnects += 1
                    if reconnects > self.max_reconnects:
                        self._failed = True
                        self._connected.set()
                        logger.error("LiveStreamReader exceeded max reconnects (%d) for %r", self.max_reconnects, self.source)
                        return
                    time.sleep(self.reconnect_delay_sec)
                    continue
                reconnects = 0

            ok, frame = self._cap.read()
            if not ok or frame is None:
                logger.warning("Live stream frame read failed for %r; reconnecting...", self.source)
                self._cap.release()
                self._cap = None
                time.sleep(self.reconnect_delay_sec)
                continue

            now = time.monotonic()
            with self._lock:
                self._latest_frame = frame
                self._latest_ts = now
                self._frame_seq += 1
            if not self._connected.is_set():
                self._connected.set()

        if self._cap is not None:
            self._cap.release()
            self._cap = None

    def read_latest(self) -> Tuple[int, float, Optional[np.ndarray]]:
        with self._lock:
            if self._latest_frame is None:
                return self._frame_seq, self._latest_ts, None
            return self._frame_seq, self._latest_ts, self._latest_frame.copy()

    def stop(self) -> None:
        self._stopped.set()
        if self._thread.is_alive():
            self._thread.join(timeout=2.0)
        if self._cap is not None:
            self._cap.release()
            self._cap = None


class VideoSource:
    """Unified video source supporting recorded video files, live RTSP streams, and webcams."""

    def __init__(
        self,
        source: Union[str, int, Path],
        sample_fps: Optional[float] = None,
    ) -> None:
        self.raw_source = source
        self.cv_source, self.is_live = normalize_source(source)
        profile = get_runtime_profile()
        self.sample_fps = float(sample_fps if sample_fps is not None else profile.sample_fps)
        if self.sample_fps <= 0:
            raise ValueError("sample_fps must be > 0")

        self.source_fps: float = 25.0
        self.total_frames: int = 0
        self.width: int = 0
        self.height: int = 0
        self.duration_sec: float = 0.0

        self._file_cap: Optional[cv2.VideoCapture] = None
        self._live_reader: Optional[LiveStreamReader] = None

        if self.is_live:
            self._live_reader = LiveStreamReader(self.cv_source).start()
            self.source_fps = self._live_reader.source_fps
            self.width = self._live_reader.width
            self.height = self._live_reader.height
        else:
            path = Path(str(self.cv_source))
            if not path.is_file():
                raise FileNotFoundError(f"Video file not found: {path}")
            cap = cv2.VideoCapture(str(path))
            if not cap.isOpened():
                cap.release()
                raise IOError(f"Cannot open video file: {path}")
            self._file_cap = cap
            fps = cap.get(cv2.CAP_PROP_FPS)
            self.source_fps = float(fps) if fps and fps > 0 else 25.0
            self.total_frames = max(0, int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0))
            self.width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
            self.height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
            self.duration_sec = round(self.total_frames / self.source_fps, 3) if self.source_fps > 0 else 0.0

    def info(self) -> Dict[str, Any]:
        return {
            "source": str(self.raw_source),
            "is_live": self.is_live,
            "source_fps": round(self.source_fps, 2),
            "total_frames": self.total_frames,
            "resolution": f"{self.width}x{self.height}",
            "duration_sec": self.duration_sec,
            "sample_fps": self.sample_fps,
        }

    def frames(
        self,
        sample_fps: Optional[float] = None,
        max_duration_sec: Optional[float] = None,
        stop_event: Optional[threading.Event] = None,
    ) -> Generator[Tuple[int, float, np.ndarray], None, None]:
        """Yield `(sample_id, timestamp_sec, frame_bgr)` at `sample_fps`."""
        eff_fps = float(sample_fps if sample_fps is not None else self.sample_fps)
        interval_sec = 1.0 / max(0.05, eff_fps)

        if self.is_live:
            assert self._live_reader is not None
            start_t = time.monotonic()
            sample_id = 0
            last_seq = -1
            next_due = start_t
            while True:
                if stop_event is not None and stop_event.is_set():
                    break
                now = time.monotonic()
                elapsed = now - start_t
                if max_duration_sec is not None and elapsed >= max_duration_sec:
                    break
                if now < next_due:
                    time.sleep(min(0.02, next_due - now))
                    continue
                seq, _, frame = self._live_reader.read_latest()
                if frame is not None and seq != last_seq:
                    last_seq = seq
                    yield sample_id, round(time.monotonic() - start_t, 3), frame
                    sample_id += 1
                next_due = max(next_due + interval_sec, time.monotonic())
            return

        # Recorded video file
        assert self._file_cap is not None
        self._file_cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        frame_step = max(1, int(round(self.source_fps / eff_fps)))
        raw_index = 0
        sample_id = 0
        while True:
            if stop_event is not None and stop_event.is_set():
                break
            ok, frame = self._file_cap.read()
            if not ok or frame is None:
                break
            ts = raw_index / self.source_fps
            if max_duration_sec is not None and ts > max_duration_sec:
                break
            if raw_index % frame_step == 0:
                yield sample_id, round(ts, 3), frame
                sample_id += 1
            raw_index += 1

    def sample_n_sharp_captures(
        self,
        num_captures: int = 10,
        window_frames: int = 4,
        live_interval_sec: float = 1.0,
        stop_event: Optional[threading.Event] = None,
    ) -> List[Tuple[int, float, np.ndarray, float]]:
        """Sample `num_captures` evenly spaced sharp frames across a video or live stream.

        Returns list of `(capture_index [0..N-1], timestamp_sec, frame_bgr, sharpness)`.
        """
        if num_captures <= 0:
            return []

        if self.is_live:
            assert self._live_reader is not None
            captures: List[Tuple[int, float, np.ndarray, float]] = []
            start_t = time.monotonic()
            for idx in range(num_captures):
                if stop_event is not None and stop_event.is_set():
                    break
                if idx > 0:
                    time.sleep(max(0.1, live_interval_sec))
                # Pick sharpest of 3 quick grabs
                best_frame: Optional[np.ndarray] = None
                best_sharp = -1.0
                best_ts = 0.0
                for _ in range(3):
                    _, _, frm = self._live_reader.read_latest()
                    if frm is not None:
                        sh = frame_sharpness(frm)
                        if sh > best_sharp:
                            best_sharp = sh
                            best_frame = frm
                            best_ts = time.monotonic() - start_t
                    time.sleep(0.04)
                if best_frame is not None:
                    captures.append((idx, round(best_ts, 3), best_frame, round(best_sharp, 2)))
            return captures

        # Recorded file: compute target center frames at (i + 0.5) / num_captures
        assert self._file_cap is not None
        total = self.total_frames
        if total <= 0:
            # Fallback if container lacks frame count header: read sequentially once
            all_frames: List[Tuple[float, np.ndarray]] = []
            self._file_cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ridx = 0
            while True:
                ok, frm = self._file_cap.read()
                if not ok or frm is None:
                    break
                all_frames.append((ridx / self.source_fps, frm))
                ridx += 1
            if not all_frames:
                return []
            results: List[Tuple[int, float, np.ndarray, float]] = []
            n_avail = len(all_frames)
            for cidx in range(num_captures):
                center = min(n_avail - 1, int(((cidx + 0.5) / num_captures) * n_avail))
                lo = max(0, center - window_frames // 2)
                hi = min(n_avail, center + window_frames // 2 + 1)
                best_ts, best_frm = all_frames[center]
                best_sh = frame_sharpness(best_frm)
                for k in range(lo, hi):
                    sh = frame_sharpness(all_frames[k][1])
                    if sh > best_sh:
                        best_sh = sh
                        best_ts, best_frm = all_frames[k]
                results.append((cidx, round(best_ts, 3), best_frm.copy(), round(best_sh, 2)))
            return results

        results = []
        half_w = max(0, window_frames // 2)
        for cidx in range(num_captures):
            if stop_event is not None and stop_event.is_set():
                break
            center = min(total - 1, max(0, int(((cidx + 0.5) / num_captures) * total)))
            start_f = max(0, center - half_w)
            end_f = min(total - 1, center + half_w)

            self._file_cap.set(cv2.CAP_PROP_POS_FRAMES, start_f)
            best_frame = None
            best_sharp = -1.0
            best_fidx = center

            for fidx in range(start_f, end_f + 1):
                ok, frm = self._file_cap.read()
                if not ok or frm is None:
                    break
                sh = frame_sharpness(frm)
                if sh > best_sharp:
                    best_sharp = sh
                    best_frame = frm
                    best_fidx = fidx

            if best_frame is not None:
                ts = best_fidx / self.source_fps
                results.append((cidx, round(ts, 3), best_frame, round(best_sharp, 2)))

        return results

    def release(self) -> None:
        if self._live_reader is not None:
            self._live_reader.stop()
            self._live_reader = None
        if self._file_cap is not None:
            if self._file_cap.isOpened():
                self._file_cap.release()
            self._file_cap = None

    def __enter__(self) -> "VideoSource":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.release()

    def __del__(self) -> None:
        try:
            self.release()
        except Exception:
            pass
