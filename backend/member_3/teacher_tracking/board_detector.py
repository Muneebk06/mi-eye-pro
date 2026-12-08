"""Frame-level whiteboard interaction detection from pose keypoints and board polygon."""

import json
from pathlib import Path
from typing import List, Optional, Sequence, Union

import cv2
import numpy as np


class BoardDetector:
    """Check whether either teacher wrist reaches into the calibrated board surface."""

    def __init__(
        self,
        config_path: Union[str, Path],
        min_confidence: float = 0.50,
        reach_threshold: float = 0.15,
    ) -> None:
        with Path(config_path).open("r", encoding="utf-8") as handle:
            config = json.load(handle)

        self.board_surface: List[List[float]] = config.get("zones", {}).get("board_surface", [])
        self.min_confidence = float(min_confidence)
        self.reach_threshold = float(reach_threshold)

    def has_board_surface(self) -> bool:
        """Return True when `board_surface` polygon has at least 3 vertices."""
        return len(self.board_surface) >= 3

    def get_board_polygon(self, frame: np.ndarray) -> np.ndarray:
        """Project normalized `board_surface` polygon onto pixel coordinates."""
        if not self.has_board_surface():
            return np.empty((0, 2), dtype=np.int32)
        height, width = frame.shape[:2]
        polygon = [[int(round(x * width)), int(round(y * height))] for x, y in self.board_surface]
        return np.array(polygon, dtype=np.int32)

    def valid_keypoint(self, keypoint: Sequence[float]) -> bool:
        x, y, confidence = float(keypoint[0]), float(keypoint[1]), float(keypoint[2])
        return confidence >= self.min_confidence and x > 0.0 and y > 0.0

    def detect(self, pose: Optional[np.ndarray], frame: np.ndarray) -> str:
        """Return `possible_interaction`, `no_interaction_evidence`, or `unknown`."""
        if pose is None or len(pose) < 11 or not self.has_board_surface():
            return "unknown"

        left_shoulder = pose[5]
        right_shoulder = pose[6]
        if not self.valid_keypoint(left_shoulder) or not self.valid_keypoint(right_shoulder):
            return "unknown"

        shoulder_width = float(np.linalg.norm(np.asarray(left_shoulder[:2]) - np.asarray(right_shoulder[:2])))
        if shoulder_width < 5.0:
            return "unknown"

        left_boundary = min(float(left_shoulder[0]), float(right_shoulder[0]))
        right_boundary = max(float(left_shoulder[0]), float(right_shoulder[0]))
        shoulder_y = (float(left_shoulder[1]) + float(right_shoulder[1])) / 2.0
        margin = shoulder_width * self.reach_threshold
        board_polygon = self.get_board_polygon(frame)

        valid_wrists = 0
        for index in (9, 10):
            wrist = pose[index]
            if not self.valid_keypoint(wrist):
                continue
            valid_wrists += 1
            wx, wy = float(wrist[0]), float(wrist[1])

            inside_board = cv2.pointPolygonTest(board_polygon, (wx, wy), False) >= 0
            hand_extended = (
                wx < left_boundary - margin
                or wx > right_boundary + margin
                or wy < shoulder_y - margin
            )
            if inside_board and hand_extended:
                return "possible_interaction"

        if valid_wrists < 2:
            return "unknown"
        return "no_interaction_evidence"
