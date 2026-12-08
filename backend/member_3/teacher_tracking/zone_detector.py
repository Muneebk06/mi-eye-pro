"""Classroom polygon zone loading, pose/bbox position extraction, and zone resolution."""

import json
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple, Union

import cv2
import numpy as np

DEFAULT_ZONE_PRIORITY: Tuple[str, ...] = (
    "podium_area",
    "whiteboard_area",
    "student_area",
)


class ZoneDetector:
    """Detect which calibrated floor/room zone contains the tracked teacher."""

    def __init__(
        self,
        config_path: Union[str, Path],
        zone_priority: Optional[Sequence[str]] = None,
        min_confidence: float = 0.50,
    ) -> None:
        config_file = Path(config_path)
        with config_file.open("r", encoding="utf-8") as handle:
            config = json.load(handle)

        self.zones: Dict[str, List[List[float]]] = config.get("zones", {})
        cfg_priority = config.get("zone_priority")
        raw_priority: Iterable[str] = (
            zone_priority
            if zone_priority is not None
            else (cfg_priority if cfg_priority else DEFAULT_ZONE_PRIORITY)
        )
        self.zone_priority: Tuple[str, ...] = tuple(raw_priority)
        self.min_confidence = float(min_confidence)

        self.colors: Dict[str, Tuple[int, int, int]] = {
            "board_surface": (255, 0, 180),
            "whiteboard_area": (0, 255, 0),
            "podium_area": (255, 100, 0),
            "student_area": (0, 180, 255),
        }

    def has_zone(self, zone_name: str) -> bool:
        """Return True when the optional zone exists and defines >= 3 vertices."""
        pts = self.zones.get(zone_name)
        return bool(pts and len(pts) >= 3)

    def get_polygon(self, zone_name: str, frame: np.ndarray) -> np.ndarray:
        """Convert normalized [0..1] polygon vertices into frame pixel coordinates."""
        height, width = frame.shape[:2]
        points = self.zones[zone_name]
        polygon = [[int(round(x * width)), int(round(y * height))] for x, y in points]
        return np.array(polygon, dtype=np.int32)

    def _valid_kp(self, keypoint: Sequence[float]) -> bool:
        x, y, conf = float(keypoint[0]), float(keypoint[1]), float(keypoint[2])
        return conf >= self.min_confidence and x > 0.0 and y > 0.0

    def get_position(
        self,
        pose: Optional[np.ndarray],
        bbox: Optional[Sequence[float]],
    ) -> Tuple[Optional[Tuple[int, int]], str]:
        """Estimate teacher reference point with graceful pose-to-bbox fallbacks.

        Order:
            1. `shoulder_midpoint`: COCO shoulders (5, 6) both reliable.
            2. `bbox_upper_torso`: Bounding-box horizontal center at upper-torso plane
               (`y1 + 0.25 * height`), keeping alignment with shoulder-calibrated zones.
            3. `single_shoulder`: Single reliable shoulder keypoint when bbox is absent.
            4. `hip_midpoint`: COCO hips (11, 12) when shoulders and bbox are absent.
            5. `unknown`: Unable to estimate position reliably.
        """
        if pose is not None and len(pose) >= 7:
            left_sh = pose[5]
            right_sh = pose[6]
            if self._valid_kp(left_sh) and self._valid_kp(right_sh):
                cx = int(round((float(left_sh[0]) + float(right_sh[0])) / 2.0))
                cy = int(round((float(left_sh[1]) + float(right_sh[1])) / 2.0))
                return (cx, cy), "shoulder_midpoint"

        if bbox is not None and len(bbox) >= 4:
            x1, y1, x2, y2 = (float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3]))
            if x2 > x1 and y2 > y1:
                cx = int(round((x1 + x2) / 2.0))
                cy = int(round(y1 + 0.25 * (y2 - y1)))
                return (cx, cy), "bbox_upper_torso"

        if pose is not None:
            for idx in (5, 6):
                if len(pose) > idx and self._valid_kp(pose[idx]):
                    return (int(round(float(pose[idx][0]))), int(round(float(pose[idx][1])))), "single_shoulder"
            if len(pose) >= 13 and self._valid_kp(pose[11]) and self._valid_kp(pose[12]):
                cx = int(round((float(pose[11][0]) + float(pose[12][0])) / 2.0))
                cy = int(round((float(pose[11][1]) + float(pose[12][1])) / 2.0))
                return (cx, cy), "hip_midpoint"

        return None, "unknown"

    def _ordered_zone_names(self) -> List[str]:
        """Return configured region zone names (excluding `board_surface`) in priority order."""
        ordered: List[str] = []
        for name in self.zone_priority:
            if name != "board_surface" and self.has_zone(name) and name not in ordered:
                ordered.append(name)
        for name in self.zones:
            if name != "board_surface" and self.has_zone(name) and name not in ordered:
                ordered.append(name)
        return ordered

    def get_matching_zones(self, position: Optional[Tuple[int, int]], frame: np.ndarray) -> List[str]:
        """Return all calibrated non-board polygons containing `position` in priority order."""
        if position is None:
            return []
        pt = (float(position[0]), float(position[1]))
        matches: List[str] = []
        for name in self._ordered_zone_names():
            polygon = self.get_polygon(name, frame)
            if cv2.pointPolygonTest(polygon, pt, False) >= 0:
                matches.append(name)
        return matches

    def detect_zone(self, position: Optional[Tuple[int, int]], frame: np.ndarray) -> str:
        """Resolve `position` to a single deterministic zone using `zone_priority`."""
        if position is None:
            return "unknown"
        matches = self.get_matching_zones(position, frame)
        if matches:
            return matches[0]
        return "other"

    def draw_zones(self, frame: np.ndarray) -> np.ndarray:
        """Overlay all present calibrated zones safely (even when optional zones are absent)."""
        if not self.zones:
            return frame

        overlay = frame.copy()
        valid_names = [name for name in self.zones if self.has_zone(name)]
        for name in valid_names:
            polygon = self.get_polygon(name, frame)
            color = self.colors.get(name, (200, 200, 200))
            cv2.fillPoly(overlay, [polygon], color)

        blended = cv2.addWeighted(overlay, 0.15, frame, 0.85, 0)
        for name in valid_names:
            polygon = self.get_polygon(name, frame)
            color = self.colors.get(name, (200, 200, 200))
            cv2.polylines(blended, [polygon], True, color, 2)
            x, y = polygon[0]
            cv2.putText(
                blended,
                name,
                (int(x), max(int(y) - 10, 20)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.7,
                color,
                2,
            )
        return blended
