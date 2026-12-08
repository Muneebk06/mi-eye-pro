"""Unit tests for Member 3 Teacher Board & Movement Tracking."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.member_3.teacher_tracking import (  # noqa: E402
    BoardActivityTracker,
    BoardDetector,
    DurationTracker,
    TeacherBoardTracker,
    TeacherTrackingConfig,
    ZoneDetector,
)
from backend.member_3.teacher_tracking.evaluate_teacher_tracking import compute_teacher_metrics  # noqa: E402


def make_pose(
    left_shoulder=(0.0, 0.0, 0.0),
    right_shoulder=(0.0, 0.0, 0.0),
    left_wrist=(0.0, 0.0, 0.0),
    right_wrist=(0.0, 0.0, 0.0),
    left_hip=(0.0, 0.0, 0.0),
    right_hip=(0.0, 0.0, 0.0),
) -> np.ndarray:
    """Create a (17, 3) COCO keypoint array cleanly."""
    pose = np.zeros((17, 3), dtype=np.float32)
    pose[5] = left_shoulder
    pose[6] = right_shoulder
    pose[9] = left_wrist
    pose[10] = right_wrist
    pose[11] = left_hip
    pose[12] = right_hip
    return pose


def write_test_zone_file(tmp_path: Path, include_student_area: bool = True, overlap_podium_board: bool = False) -> Path:
    zones = {
        "board_surface": [[0.1, 0.1], [0.1, 0.45], [0.55, 0.45], [0.55, 0.1]],
        "whiteboard_area": [[0.1, 0.4], [0.1, 0.9], [0.45, 0.9], [0.45, 0.4]],
        "podium_area": [[0.35 if overlap_podium_board else 0.50, 0.4], [0.35 if overlap_podium_board else 0.50, 0.9], [0.70, 0.9], [0.70, 0.4]],
    }
    if include_student_area:
        zones["student_area"] = [[0.75, 0.4], [0.75, 0.95], [0.98, 0.95], [0.98, 0.4]]
    cfg = {
        "camera_id": "unit_test_cam",
        "frame_width": 1000,
        "frame_height": 1000,
        "zones": zones,
    }
    out = tmp_path / "zones.json"
    out.write_text(json.dumps(cfg), encoding="utf-8")
    return out


class TestTeacherTracking(unittest.TestCase):
    def test_zone_polygon_conversion_and_position_fallbacks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = write_test_zone_file(Path(tmp))
            zd = ZoneDetector(cfg_path)
            frame = np.zeros((500, 1000, 3), dtype=np.uint8)
            poly = zd.get_polygon("whiteboard_area", frame)
            self.assertEqual(poly.shape, (4, 2))
            self.assertEqual(tuple(poly[0]), (100, 200))

            # 1. Reliable pose shoulders -> shoulder_midpoint
            pose = make_pose(left_shoulder=(200, 300, 0.9), right_shoulder=(300, 300, 0.9))
            pos, src = zd.get_position(pose, [150, 200, 350, 700])
            self.assertEqual(pos, (250, 300))
            self.assertEqual(src, "shoulder_midpoint")

            # 2. Low-confidence pose falls back cleanly to bbox upper torso
            low_pose = make_pose(left_shoulder=(200, 300, 0.1), right_shoulder=(300, 300, 0.2))
            pos2, src2 = zd.get_position(low_pose, [150, 200, 350, 600])
            self.assertEqual(pos2, (250, 300))
            self.assertEqual(src2, "bbox_upper_torso")

            # 3. Missing pose + None bbox -> unknown
            pos3, src3 = zd.get_position(None, None)
            self.assertIsNone(pos3)
            self.assertEqual(src3, "unknown")

    def test_overlapping_zones_resolved_by_priority_and_real_calibration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = write_test_zone_file(Path(tmp), overlap_podium_board=True)
            zd = ZoneDetector(cfg_path)
            frame = np.zeros((1000, 1000, 3), dtype=np.uint8)
            # Point (400, 600) sits inside BOTH whiteboard_area [100..450] and podium_area [350..700].
            matches = zd.get_matching_zones((400, 600), frame)
            self.assertEqual(matches, ["podium_area", "whiteboard_area"])
            self.assertEqual(zd.detect_zone((400, 600), frame), "podium_area")

        # Also test actual calibrated file known to overlap and omit student_area.
        real_cal = REPO_ROOT / "dataset" / "member_3" / "teacher_tracking" / "calibration" / "test_03_board_podium_IMG_7410_zones.json"
        if real_cal.is_file():
            zd_real = ZoneDetector(real_cal)
            real_frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
            overlap_pt = (int(0.38 * 1920), int(0.65 * 1080))
            self.assertFalse(zd_real.has_zone("student_area"))
            self.assertEqual(zd_real.detect_zone(overlap_pt, real_frame), "podium_area")
            self.assertNotEqual(zd_real.detect_zone(overlap_pt, real_frame), "overlapping_zones")

    def test_missing_student_area_and_percentages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = write_test_zone_file(Path(tmp), include_student_area=False)
            tracker = TeacherBoardTracker(cfg_path)
            frame = np.zeros((1000, 1000, 3), dtype=np.uint8)

            # Teacher stays in whiteboard_area across [0..4s], transitions to "other" at t=5s and stays to t=6s.
            tracker.update(1, [200, 500, 300, 900], None, frame, 0.0)
            tracker.update(1, [200, 500, 300, 900], None, frame, 4.0)
            tracker.update(1, [800, 500, 900, 900], None, frame, 5.0)
            res = tracker.update(1, [800, 500, 900, 900], None, frame, 6.0)
            self.assertEqual(res["current_zone"], "other")
            self.assertAlmostEqual(res["zone_durations"]["whiteboard_area"], 5.0, places=3)
            self.assertAlmostEqual(res["zone_durations"]["other"], 1.0, places=3)
            self.assertAlmostEqual(sum(res["zone_percentages"].values()), 100.0, places=1)

    def test_track_id_change_preserves_durations_and_reset_clears(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = write_test_zone_file(Path(tmp))
            cfg = TeacherTrackingConfig(board_confirmation_time=1.0, board_max_gap_sec=0.6, loss_grace_sec=2.0)
            tracker = TeacherBoardTracker(cfg_path, config=cfg)
            frame = np.zeros((1000, 1000, 3), dtype=np.uint8)

            pose_write = make_pose(
                left_shoulder=(220, 500, 0.9),
                right_shoulder=(280, 500, 0.9),
                left_wrist=(230, 560, 0.9),
                right_wrist=(350, 300, 0.95),  # extended up inside board_surface!
            )

            for ts in (0.0, 0.4, 0.8, 1.2, 1.5):
                tracker.update(1, [180, 420, 320, 900], pose_write, frame, ts)
            # Temporary loss of detection at t=2.0 should NOT erase accumulated 1.5s.
            lost_res = tracker.update(1, None, None, frame, 2.0)
            self.assertEqual(lost_res["current_zone"], "unknown")
            self.assertAlmostEqual(lost_res["zone_durations"]["whiteboard_area"], 2.0, places=3)
            self.assertTrue(any(e["type"] == "board_usage_end" for e in lost_res["events"]))

            # BoT-SORT assigns track ID 7 at t=3.0 in podium_area -> MUST retain prior durations!
            res = tracker.update(7, [550, 450, 650, 900], None, frame, 3.0)
            self.assertEqual(res["person_id"], 7)
            self.assertAlmostEqual(res["zone_durations"]["whiteboard_area"], 2.0, places=3)
            self.assertAlmostEqual(res["zone_durations"]["unknown"], 1.0, places=3)
            self.assertTrue(any(e["type"] == "track_id_changed" for e in res["events"]))
            self.assertTrue(any(e["type"] == "board_usage_start" for e in res["events"]))

            # Track matcher re-acquires close ID cleanly.
            tid, matched_box, _ = tracker.match_teacher_track(
                [(12, [555, 452, 652, 902], None)], frame.shape, 3.2
            )
            self.assertEqual(tid, 12)
            self.assertIsNotNone(matched_box)

            # Explicit reset clears durations and events completely.
            tracker.reset()
            self.assertIsNone(tracker.person_id)
            self.assertEqual(tracker.duration_tracker.get_total_duration(), 0.0)
            self.assertEqual(tracker.events, [])

    def test_metrics_computation(self) -> None:
        metrics = compute_teacher_metrics(
            [
                {"gt_zone": "podium_area", "pred_zone": "podium_area", "gt_board": False, "pred_board": False},
                {"gt_zone": "whiteboard_area", "pred_zone": "whiteboard_area", "gt_board": True, "pred_board": True},
            ],
            pred_durations={"whiteboard_area": 10.0, "podium_area": 5.0},
            gt_durations={"whiteboard_area": 11.0, "podium_area": 5.0},
        )
        self.assertEqual(metrics["zone_accuracy"], 1.0)
        self.assertEqual(metrics["board_usage"]["f1"], 1.0)
        self.assertAlmostEqual(metrics["duration_mae_sec"], 0.5, places=3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
