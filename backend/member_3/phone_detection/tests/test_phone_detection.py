"""Unit tests for Member 3 Student Phone Usage Detection & Evaluation Metrics."""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import torch

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.member_3.phone_detection import (  # noqa: E402
    PhoneCandidate,
    PhoneDetectionConfig,
    PhoneUsageDetector,
    TemporalPhoneFilter,
    associate_phones_to_students,
    evaluate_pose_cues,
)
from backend.member_3.phone_detection.evaluation.metrics import (  # noqa: E402
    compute_phone_metrics,
    match_frame_predictions,
)
from backend.member_3.phone_detection.phone_detector import (  # noqa: E402
    apply_secondary_filter,
    check_box_geometry,
)


def make_student_pose(
    left_shoulder=(0, 0, 0),
    right_shoulder=(0, 0, 0),
    nose=(0, 0, 0),
    left_wrist=(0, 0, 0),
    right_wrist=(0, 0, 0),
) -> np.ndarray:
    pose = np.zeros((17, 3), dtype=np.float32)
    pose[0] = nose
    pose[5] = left_shoulder
    pose[6] = right_shoulder
    pose[9] = left_wrist
    pose[10] = right_wrist
    return pose


class TestPhoneDetection(unittest.TestCase):
    def test_phone_box_geometry_and_secondary_pen_filter(self) -> None:
        cfg = PhoneDetectionConfig(filter_mode="hybrid", pen_reject_conf=0.35, max_aspect_ratio=4.0)
        frame_shape = (1080, 1920, 3)

        # Skinny vertical pen box -> rejected by geometry aspect ratio.
        ok, reason, aspect = check_box_geometry((100, 100, 112, 180), frame_shape, max_aspect_ratio=4.0)
        self.assertFalse(ok)
        self.assertEqual(reason, "rejected_extreme_aspect_ratio")
        self.assertGreater(aspect, 4.0)

        # Normal handheld aspect ratio, but MobileNet predicts `ballpoint` strongly.
        passed, f_reason, lbl, _, _ = apply_secondary_filter(
            (300, 300, 350, 380),
            0.32,
            frame_shape,
            [("ballpoint", 0.72), ("fountain pen", 0.15)],
            cfg,
        )
        self.assertFalse(passed)
        self.assertTrue(f_reason.startswith("rejected_pen_verifier"))
        self.assertEqual(lbl, "ballpoint")

        # Valid phone prediction passes cleanly.
        passed2, f_reason2, _, _, _ = apply_secondary_filter(
            (300, 300, 350, 375),
            0.65,
            frame_shape,
            [("cellular telephone", 0.80)],
            cfg,
        )
        self.assertTrue(passed2)
        self.assertEqual(f_reason2, "passed")

    def test_one_to_one_person_phone_association_and_missing_pose(self) -> None:
        cfg = PhoneDetectionConfig()
        # Two adjacent students; phone sits on Student 1's side near Student 1's wrist.
        s1_pose = make_student_pose(
            left_shoulder=(120, 200, 0.9),
            right_shoulder=(200, 200, 0.9),
            nose=(160, 150, 0.9),
            right_wrist=(175, 290, 0.9),
        )
        s2_pose = make_student_pose(
            left_shoulder=(260, 200, 0.9),
            right_shoulder=(340, 200, 0.9),
            nose=(300, 150, 0.9),
            left_wrist=(310, 290, 0.9),
        )
        students = [
            (1, [100, 120, 260, 420], s1_pose),
            (2, [230, 120, 380, 420], s2_pose),
        ]
        phone = PhoneCandidate(
            bbox=(165, 280, 210, 325),
            conf=0.68,
            aspect_ratio=1.0,
            filter_passed=True,
            filter_reason="passed",
        )
        assigned = associate_phones_to_students(students, [phone], cfg)
        self.assertIn(1, assigned)
        self.assertNotIn(2, assigned)
        self.assertTrue(assigned[1][1]["hand_near_phone"])

        # Missing pose still works gracefully with geometric box containment.
        cue_no_pose = evaluate_pose_cues(None, [100, 120, 260, 420], phone.bbox, cfg)
        self.assertFalse(cue_no_pose["pose_available"])
        self.assertFalse(cue_no_pose["pose_evidence"])

    def test_invalid_bbox_and_unused_desk_phone_handling(self) -> None:
        cfg = PhoneDetectionConfig(min_confirm_frames=2, min_confirm_duration_sec=0.2)
        tracker = PhoneUsageDetector(config=cfg)
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)

        # Invalid bbox -> idle cleanly without crashing.
        bad = tracker.update(9, [200, 200, 100, 100], None, frame, 0.0, phone_detections=[])
        self.assertFalse(bad["phone_usage"])
        self.assertEqual(bad["status"], "idle")

        # Student wrists clearly high/writing near chest while phone sits far away on lower desk edge -> uncertain, not confirmed active use!
        writing_pose = make_student_pose(
            left_shoulder=(300, 200, 0.9),
            right_shoulder=(400, 200, 0.9),
            nose=(350, 150, 0.9),
            left_wrist=(330, 220, 0.9),
            right_wrist=(370, 225, 0.9),
        )
        desk_phone = PhoneCandidate(
            bbox=(465, 455, 500, 495),
            conf=0.45,
            aspect_ratio=1.1,
            filter_passed=True,
            filter_reason="passed",
        )
        out1 = tracker.update(3, [260, 120, 510, 500], writing_pose, frame, 0.0, phone_detections=[desk_phone])
        out2 = tracker.update(3, [260, 120, 510, 500], writing_pose, frame, 0.5, phone_detections=[desk_phone])
        self.assertFalse(out2["phone_usage"])
        self.assertEqual(out2["status"], "uncertain")
        self.assertTrue(out2["evidence"]["unused_desk_suspected"])

    def test_temporal_confirmation_miss_grace_and_reset(self) -> None:
        cfg = PhoneDetectionConfig(
            min_confirm_frames=3,
            min_confirm_duration_sec=0.4,
            window_sec=2.0,
            miss_grace_sec=0.6,
            inactive_reset_sec=2.5,
        )
        tracker = PhoneUsageDetector(config=cfg)
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        sbox = [100, 100, 300, 450]
        pose = make_student_pose(
            left_shoulder=(150, 180, 0.9),
            right_shoulder=(250, 180, 0.9),
            right_wrist=(200, 270, 0.95),
        )
        phone = PhoneCandidate(
            bbox=(185, 255, 225, 300),
            conf=0.60,
            aspect_ratio=1.1,
            filter_passed=True,
            filter_reason="passed",
        )

        # Frame 1 & 2 -> candidate (not confirmed on single frame!).
        r1 = tracker.update(12, sbox, pose, frame, 0.0, phone_detections=[phone])
        self.assertFalse(r1["phone_usage"])
        self.assertEqual(r1["status"], "candidate")

        r2 = tracker.update(12, sbox, pose, frame, 0.25, phone_detections=[phone])
        self.assertFalse(r2["phone_usage"])
        self.assertEqual(r2["status"], "candidate")

        # Frame 3 at 0.5s -> reaches confirmation!
        r3 = tracker.update(12, sbox, pose, frame, 0.5, phone_detections=[phone])
        self.assertTrue(r3["phone_usage"])
        self.assertEqual(r3["status"], "confirmed")
        self.assertEqual(r3["new_events"][0]["type"], "phone_usage_start")

        # Brief detector drop at 0.8s (within 0.6s miss grace) -> remains confirmed!
        r4 = tracker.update(12, sbox, pose, frame, 0.8, phone_detections=[])
        self.assertTrue(r4["phone_usage"])
        self.assertTrue(r4["evidence"]["in_grace_period"])

        # Extended absence past miss grace (1.3s > 0.5 + 0.6) -> ends cleanly!
        r5 = tracker.update(12, sbox, pose, frame, 1.3, phone_detections=[])
        self.assertFalse(r5["phone_usage"])
        self.assertEqual(r5["new_events"][0]["type"], "phone_usage_end")

        # Reset behavior clears student states and events.
        tracker.reset(12)
        self.assertEqual(tracker.get_all_events(), [])

    def test_evaluation_metrics_separate_sources_and_exclude_uncertain(self) -> None:
        gt_rows = [
            {
                "sample_id": "S1",
                "priority_tier": "primary",
                "original_source": "university_phone_frames",
                "source_group": "g1",
                "frame_path": "f1.jpg",
                "bbox_x1": "10",
                "bbox_y1": "10",
                "bbox_x2": "50",
                "bbox_y2": "50",
                "object_label": "phone",
                "verification_status": "verified",
            },
            {
                "sample_id": "S2",
                "priority_tier": "primary",
                "original_source": "university_phone_frames",
                "source_group": "g1",
                "frame_path": "f1.jpg",
                "bbox_x1": "100",
                "bbox_y1": "100",
                "bbox_x2": "130",
                "bbox_y2": "130",
                "object_label": "pen",
                "verification_status": "verified",
            },
            {
                "sample_id": "S3",
                "priority_tier": "supplementary",
                "original_source": "roboflow_student_phone",
                "source_group": "rf1",
                "frame_path": "f2.jpg",
                "bbox_x1": "20",
                "bbox_y1": "20",
                "bbox_x2": "60",
                "bbox_y2": "60",
                "object_label": "uncertain",
                "verification_status": "verified",
            },
        ]
        preds = {
            "f1.jpg": [
                PhoneCandidate((12, 12, 48, 48), 0.70, 1.0, True, "passed"),  # matches S1 phone
                PhoneCandidate((102, 102, 128, 128), 0.30, 1.0, True, "passed"),  # false positive on S2 pen
            ],
            "f2.jpg": [],
        }
        matched = match_frame_predictions(gt_rows, preds, iou_thresh=0.3)
        report = compute_phone_metrics(matched)
        self.assertEqual(report["evaluated_samples"], 2)
        self.assertEqual(report["excluded_uncertain"], 1)
        self.assertEqual(report["overall"]["tp"], 1)
        self.assertEqual(report["overall"]["fp"], 1)
        self.assertEqual(report["overall"]["pen_fp"], 1)
        self.assertAlmostEqual(report["overall"]["precision"], 0.5, places=3)
        self.assertIn("primary", report["by_priority_tier"])

    def test_multi_student_batch_unique_assignment(self) -> None:
        cfg = PhoneDetectionConfig(min_confirm_frames=1, min_confirm_duration_sec=0.0)
        tracker = PhoneUsageDetector(config=cfg)
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        s1_pose = make_student_pose(left_shoulder=(120, 200, 0.9), right_shoulder=(200, 200, 0.9), right_wrist=(175, 290, 0.95))
        s2_pose = make_student_pose(left_shoulder=(250, 200, 0.9), right_shoulder=(330, 200, 0.9), left_wrist=(290, 290, 0.95))
        students = [(10, [100, 120, 260, 420], s1_pose), (20, [225, 120, 380, 420], s2_pose)]
        phone = PhoneCandidate((170, 280, 205, 315), 0.72, 1.0, True, "passed")

        outputs, _ = tracker.update_batch(students, frame, 0.0, phone_detections=[phone])
        detected_ids = [o["person_id"] for o in outputs if o["phone_detected"]]
        self.assertEqual(detected_ids, [10])
        self.assertEqual([o["person_id"] for o in outputs if o["phone_usage"]], [10])


if __name__ == "__main__":
    unittest.main(verbosity=2)
