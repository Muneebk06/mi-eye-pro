import cv2
import json
import numpy as np


class BoardDetector:

    def __init__(self, config_path):

        with open(config_path, "r") as file:
            config = json.load(file)

        self.board_surface = config["zones"]["board_surface"]

        self.min_confidence = 0.5
        self.reach_threshold = 0.15

    def get_board_polygon(self, frame):

        height, width = frame.shape[:2]

        polygon = []

        for x, y in self.board_surface:

            polygon.append([
                int(x * width),
                int(y * height)
            ])

        return np.array(polygon, dtype=np.int32)

    def valid_keypoint(self, keypoint):

        x, y, confidence = keypoint

        return (
            confidence >= self.min_confidence
            and x > 0
            and y > 0
        )

    def detect(self, pose, frame):

        if pose is None:
            return "unknown"

        left_shoulder = pose[5]
        right_shoulder = pose[6]

        # Both shoulders must be reliable
        if not self.valid_keypoint(left_shoulder):
            return "unknown"

        if not self.valid_keypoint(right_shoulder):
            return "unknown"

        shoulder_width = np.linalg.norm(
            left_shoulder[:2] - right_shoulder[:2]
        )

        if shoulder_width < 5:
            return "unknown"

        left_boundary = min(
            left_shoulder[0],
            right_shoulder[0]
        )

        right_boundary = max(
            left_shoulder[0],
            right_shoulder[0]
        )

        shoulder_y = (
            left_shoulder[1] + right_shoulder[1]
        ) / 2

        margin = shoulder_width * self.reach_threshold

        board_polygon = self.get_board_polygon(frame)

        valid_wrists = 0

        # Check both wrists
        for index in [9, 10]:

            wrist = pose[index]

            if not self.valid_keypoint(wrist):
                continue

            valid_wrists += 1

            wx, wy, confidence = wrist

            wrist_position = (
                float(wx),
                float(wy)
            )

            # Is wrist inside the board surface?
            inside_board = cv2.pointPolygonTest(
                board_polygon,
                wrist_position,
                False
            ) >= 0

            # Is the hand extended away from the body?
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