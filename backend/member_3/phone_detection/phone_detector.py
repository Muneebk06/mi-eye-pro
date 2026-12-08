"""Pretrained phone detection and secondary false-positive filtering (MobileNetV3 + geometry)."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import cv2
import numpy as np
import torch
from PIL import Image, ImageOps
from torchvision.models import MobileNet_V3_Small_Weights, mobilenet_v3_small
from ultralytics import YOLO

from .config import PhoneDetectionConfig


@dataclass
class PhoneCandidate:
    """Single detected physical mobile phone candidate with filtering metadata."""

    bbox: Tuple[int, int, int, int]
    conf: float
    aspect_ratio: float
    filter_passed: bool
    filter_reason: str
    verifier_label: str = "not_run"
    verifier_conf: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "bbox": list(self.bbox),
            "conf": round(self.conf, 4),
            "aspect_ratio": round(self.aspect_ratio, 3),
            "filter_passed": self.filter_passed,
            "filter_reason": self.filter_reason,
            "verifier_label": self.verifier_label,
            "verifier_conf": round(self.verifier_conf, 4),
        }


def resolve_device(requested: str) -> str:
    """Select GPU 0 automatically when available unless explicitly overridden."""
    if requested != "auto":
        return requested
    return "0" if torch.cuda.is_available() else "cpu"


def resolve_cell_phone_class_id(model: YOLO) -> int:
    """Locate COCO class index for `cell phone`."""
    for cid, cname in model.names.items():
        if cname == "cell phone":
            return int(cid)
    return 67


def check_box_geometry(
    box: Sequence[float],
    frame_shape: Tuple[int, ...],
    min_side_px: int = 8,
    max_aspect_ratio: float = 4.2,
    max_area_ratio: float = 0.15,
) -> Tuple[bool, str, float]:
    """Reject clearly degenerate boxes or skinny pen-like aspect ratios."""
    x1, y1, x2, y2 = (float(box[0]), float(box[1]), float(box[2]), float(box[3]))
    w = max(0.0, x2 - x1)
    h = max(0.0, y2 - y1)
    if w < min_side_px or h < min_side_px:
        return False, "rejected_too_small", 0.0

    aspect = max(w / h, h / w)
    if aspect > max_aspect_ratio:
        return False, "rejected_extreme_aspect_ratio", aspect

    fh, fw = frame_shape[:2]
    frame_area = max(1.0, float(fh * fw))
    if (w * h) / frame_area > max_area_ratio:
        return False, "rejected_too_large_for_phone", aspect

    return True, "geometry_ok", aspect


def apply_secondary_filter(
    box: Sequence[float],
    conf: float,
    frame_shape: Tuple[int, ...],
    verifier_preds: Optional[List[Tuple[str, float]]],
    cfg: PhoneDetectionConfig,
) -> Tuple[bool, str, str, float, float]:
    """Combine geometric sanity checks and optional ImageNet verifier scores."""
    geom_ok, geom_reason, aspect = check_box_geometry(
        box,
        frame_shape,
        min_side_px=cfg.min_box_side_px,
        max_aspect_ratio=cfg.max_aspect_ratio,
        max_area_ratio=cfg.max_phone_area_ratio,
    )

    top_label = verifier_preds[0][0] if verifier_preds else "not_run"
    top_conf = float(verifier_preds[0][1]) if verifier_preds else 0.0

    if cfg.filter_mode == "none":
        return True, "unfiltered", top_label, top_conf, aspect

    if cfg.filter_mode in ("geometry", "hybrid") and not geom_ok:
        return False, geom_reason, top_label, top_conf, aspect

    if cfg.filter_mode in ("mobilenet", "hybrid") and verifier_preds:
        for lbl, score in verifier_preds[:3]:
            if lbl in cfg.pen_imagenet_labels and score >= cfg.pen_reject_conf and conf < 0.70:
                return False, f"rejected_pen_verifier:{lbl}", top_label, top_conf, aspect

    return True, "passed", top_label, top_conf, aspect


class MobileNetVerifier:
    """Lightweight pretrained ImageNet MobileNetV3 crop classifier loaded strictly from local cache."""

    def __init__(self, device_str: str) -> None:
        self.torch_device = "cuda:0" if (device_str != "cpu" and torch.cuda.is_available()) else "cpu"
        weights = MobileNet_V3_Small_Weights.DEFAULT
        self.model = mobilenet_v3_small(weights=weights).to(self.torch_device)
        self.model.eval()
        self.transform = weights.transforms()
        self.categories = weights.meta["categories"]

    def classify_crop(self, crop_bgr: np.ndarray, topk: int = 3) -> List[Tuple[str, float]]:
        """Classify a padded BGR crop using aspect-preserving resize/pad."""
        if crop_bgr is None or crop_bgr.size == 0:
            return []
        rgb = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2RGB)
        pil_img = ImageOps.pad(Image.fromarray(rgb), (256, 256), color=(114, 114, 114))
        tensor = self.transform(pil_img).unsqueeze(0).to(self.torch_device)
        with torch.inference_mode():
            logits = self.model(tensor)
            probs = torch.softmax(logits[0], dim=0)
            scores, indices = torch.topk(probs, k=min(topk, len(self.categories)))
        return [(self.categories[int(i.item())], float(s.item())) for s, i in zip(scores, indices)]


class PhoneDetector:
    """Pretrained YOLO11 phone detector with optional crop verification and pen filtering."""

    def __init__(
        self,
        config: Optional[PhoneDetectionConfig] = None,
        model_path: Optional[Union[str, Path]] = None,
    ) -> None:
        self.cfg = config or PhoneDetectionConfig()
        weights_path = Path(model_path) if model_path is not None else Path(self.cfg.yolo_model_path)
        if not weights_path.is_file():
            raise FileNotFoundError(f"Pretrained YOLO weights not found: {weights_path}")

        self.device = resolve_device(self.cfg.device)
        self.model = YOLO(str(weights_path))
        self.phone_class_id = resolve_cell_phone_class_id(self.model)

        self.verifier: Optional[MobileNetVerifier] = None
        if self.cfg.filter_mode in ("mobilenet", "hybrid"):
            try:
                self.verifier = MobileNetVerifier(self.device)
            except Exception:
                # Never attempt online download failures or crash standalone phone detection.
                self.verifier = None

    def _build_candidates_from_boxes(
        self,
        frame: np.ndarray,
        raw_boxes: Sequence[Tuple[int, int, int, int, float]],
    ) -> List[PhoneCandidate]:
        fh, fw = frame.shape[:2]
        candidates: List[PhoneCandidate] = []
        for x1, y1, x2, y2, conf in raw_boxes:
            cx1 = max(0, min(fw - 1, int(x1)))
            cy1 = max(0, min(fh - 1, int(y1)))
            cx2 = max(cx1 + 1, min(fw, int(x2)))
            cy2 = max(cy1 + 1, min(fh, int(y2)))

            preds: Optional[List[Tuple[str, float]]] = None
            if self.verifier is not None and self.cfg.filter_mode in ("mobilenet", "hybrid"):
                pad_x = max(8, int((cx2 - cx1) * self.cfg.crop_pad_ratio))
                pad_y = max(8, int((cy2 - cy1) * self.cfg.crop_pad_ratio))
                crop = frame[max(0, cy1 - pad_y) : min(fh, cy2 + pad_y), max(0, cx1 - pad_x) : min(fw, cx2 + pad_x)]
                preds = self.verifier.classify_crop(crop)

            passed, reason, v_lbl, v_conf, aspect = apply_secondary_filter(
                (cx1, cy1, cx2, cy2),
                conf,
                frame.shape,
                preds,
                self.cfg,
            )
            candidates.append(
                PhoneCandidate(
                    bbox=(cx1, cy1, cx2, cy2),
                    conf=float(conf),
                    aspect_ratio=float(aspect),
                    filter_passed=passed,
                    filter_reason=reason,
                    verifier_label=v_lbl,
                    verifier_conf=v_conf,
                )
            )
        candidates.sort(key=lambda c: c.conf, reverse=True)
        return candidates

    def detect_frame(
        self,
        frame: np.ndarray,
        conf: Optional[float] = None,
        imgsz: Optional[int] = None,
    ) -> List[PhoneCandidate]:
        """Run pretrained YOLO phone detection on a full BGR frame."""
        if frame is None or frame.size == 0:
            return []

        used_conf = float(self.cfg.phone_conf if conf is None else conf)
        used_imgsz = int(self.cfg.imgsz if imgsz is None else imgsz)

        result = self.model.predict(
            frame,
            classes=[self.phone_class_id],
            conf=used_conf,
            imgsz=used_imgsz,
            device=self.device,
            half=self.cfg.use_half and self.device != "cpu",
            verbose=False,
        )[0]

        if result.boxes is None or len(result.boxes) == 0:
            return []

        xyxy = result.boxes.xyxy.cpu().numpy()
        confs = result.boxes.conf.cpu().numpy()
        raw = [(int(round(b[0])), int(round(b[1])), int(round(b[2])), int(round(b[3])), float(c)) for b, c in zip(xyxy, confs)]
        return self._build_candidates_from_boxes(frame, raw)

    def detect_in_person_crop(
        self,
        frame: np.ndarray,
        person_bbox: Sequence[float],
        conf: Optional[float] = None,
        imgsz: Optional[int] = None,
    ) -> List[PhoneCandidate]:
        """Detect physical phone inside a padded student crop, mapping boxes back to frame space."""
        if frame is None or frame.size == 0 or person_bbox is None or len(person_bbox) < 4:
            return []

        fh, fw = frame.shape[:2]
        x1, y1, x2, y2 = (float(person_bbox[0]), float(person_bbox[1]), float(person_bbox[2]), float(person_bbox[3]))
        if x2 <= x1 or y2 <= y1:
            return []

        pad_x = max(12, int((x2 - x1) * self.cfg.bbox_expand_ratio))
        pad_y = max(12, int((y2 - y1) * self.cfg.bbox_expand_ratio))
        rx1 = max(0, int(round(x1)) - pad_x)
        ry1 = max(0, int(round(y1)) - pad_y)
        rx2 = min(fw, int(round(x2)) + pad_x)
        ry2 = min(fh, int(round(y2)) + pad_y)
        crop = frame[ry1:ry2, rx1:rx2]
        if crop.size == 0:
            return []

        used_conf = float(self.cfg.phone_conf if conf is None else conf)
        used_imgsz = int(self.cfg.crop_imgsz if imgsz is None else imgsz)

        result = self.model.predict(
            crop,
            classes=[self.phone_class_id],
            conf=used_conf,
            imgsz=used_imgsz,
            device=self.device,
            half=self.cfg.use_half and self.device != "cpu",
            verbose=False,
        )[0]

        if result.boxes is None or len(result.boxes) == 0:
            return []

        xyxy = result.boxes.xyxy.cpu().numpy()
        confs = result.boxes.conf.cpu().numpy()
        raw = [
            (
                rx1 + int(round(b[0])),
                ry1 + int(round(b[1])),
                rx1 + int(round(b[2])),
                ry1 + int(round(b[3])),
                float(c),
            )
            for b, c in zip(xyxy, confs)
        ]
        return self._build_candidates_from_boxes(frame, raw)
