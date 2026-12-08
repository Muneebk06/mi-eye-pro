import cv2
import torch
import sys
from pathlib import Path
from ultralytics import YOLO

ROOT = Path(__file__).resolve().parents[3]

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1])
)

from teacher_tracking.zone_detector import ZoneDetector
from teacher_tracking.duration_tracker import DurationTracker


# File paths
MODEL_PATH = ROOT / "models/yolo11n-pose.pt"

VIDEO_PATH = ROOT / (
    "dataset/teacher_videos/test/"
    "test_03_board_podium_IMG_7410.mov"
)

CONFIG_PATH = ROOT / (
    "dataset/member_3/teacher_tracking/calibration/"
    "test_03_board_podium_IMG_7410_zones.json"
)

# Check GPU
if not torch.cuda.is_available():
    raise RuntimeError("CUDA GPU is not available")

print("GPU:", torch.cuda.get_device_name(0))

# Load components
model = YOLO(str(MODEL_PATH))
zone_detector = ZoneDetector(CONFIG_PATH)
duration_tracker = DurationTracker()

# Open video
cap = cv2.VideoCapture(str(VIDEO_PATH))
cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 1)

if not cap.isOpened():
    raise RuntimeError("Unable to open video")

fps = cap.get(cv2.CAP_PROP_FPS)

if fps <= 0:
    raise RuntimeError("Invalid video FPS")

frame_number = 0

teacher_id = None
person_boxes = []

scale_x = 1.0
scale_y = 1.0

window_name = "Teacher Duration Tracking"


# Select teacher
def select_teacher(event, x, y, flags, param):

    global teacher_id

    if event != cv2.EVENT_LBUTTONDOWN:
        return

    if teacher_id is not None:
        return

    x = x / scale_x
    y = y / scale_y

    matching_boxes = []

    for person_id, x1, y1, x2, y2 in person_boxes:

        if x1 <= x <= x2 and y1 <= y <= y2:

            area = (x2 - x1) * (y2 - y1)

            matching_boxes.append(
                (area, person_id)
            )

    if matching_boxes:

        teacher_id = min(matching_boxes)[1]

        duration_tracker.reset()

        print("Selected Teacher:", teacher_id)


# Draw duration statistics
def draw_statistics(frame, current_zone):

    durations = duration_tracker.get_durations()
    percentages = duration_tracker.get_percentages()

    lines = [
        f"Teacher ID: {teacher_id}",
        f"Current Zone: {current_zone}",
        "",
        f"Whiteboard: {durations['whiteboard_area']:.1f}s",
        f"Podium: {durations['podium_area']:.1f}s",
        f"Students: {durations['student_area']:.1f}s",
        f"Other: {durations['other']:.1f}s",
        f"Unknown: {durations['unknown']:.1f}s",
        f"Overlap: {durations['overlapping_zones']:.1f}s",
        "",
        f"Total: {duration_tracker.get_total_duration():.1f}s"
    ]

    overlay = frame.copy()

    cv2.rectangle(
        overlay,
        (10, 10),
        (440, 355),
        (0, 0, 0),
        -1
    )

    frame = cv2.addWeighted(
        overlay, 0.65,
        frame, 0.35,
        0
    )

    y = 40

    for line in lines:

        cv2.putText(
            frame,
            line,
            (25, y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.65,
            (255, 255, 255),
            2
        )

        y += 30

    return frame


cv2.namedWindow(
    window_name,
    cv2.WINDOW_AUTOSIZE
)

cv2.setMouseCallback(
    window_name,
    select_teacher
)

while True:

    ret, frame = cap.read()

    if not ret:
        break

    # Video-relative timestamp
    timestamp = frame_number / fps
    frame_number += 1

    # Pose estimation and tracking
    results = model.track(
        frame,
        persist=True,
        tracker="botsort.yaml",
        conf=0.25,
        imgsz=640,
        device=0,
        verbose=False
    )

    result = results[0]

    person_boxes = []
    teacher_index = None

    if result.boxes.id is not None:

        boxes = result.boxes.xyxy.cpu().numpy()

        ids = result.boxes.id.int().cpu().tolist()

        for i in range(len(ids)):

            x1, y1, x2, y2 = boxes[i]

            person_boxes.append(
                (ids[i], x1, y1, x2, y2)
            )

            if ids[i] == teacher_id:
                teacher_index = i

    height, width = frame.shape[:2]

    display_scale = min(
        1280 / width,
        720 / height,
        1.0
    )

    display_size = (
        int(width * display_scale),
        int(height * display_scale)
    )

    scale_x = display_size[0] / width
    scale_y = display_size[1] / height

    # Teacher not selected
    if teacher_id is None:

        annotated_frame = result.plot()

        cv2.putText(
            annotated_frame,
            "Click on the teacher",
            (20, 40),
            cv2.FONT_HERSHEY_SIMPLEX,
            1,
            (0, 255, 255),
            2
        )

    # Teacher detected
    elif teacher_index is not None:

        annotated_frame = result[teacher_index].plot()

        pose = None

        if result.keypoints is not None:

            pose = (
                result.keypoints.data[teacher_index]
                .cpu()
                .numpy()
            )

        bbox = (
            result.boxes.xyxy[teacher_index]
            .cpu()
            .numpy()
        )

        position, position_source = (
            zone_detector.get_position(pose, bbox)
        )

        current_zone = zone_detector.detect_zone(
            position,
            frame
        )

        # Update zone duration
        duration_tracker.update(
            current_zone,
            timestamp
        )

        annotated_frame = zone_detector.draw_zones(
            annotated_frame
        )

        if position is not None:

            cv2.circle(
                annotated_frame,
                position,
                10,
                (0, 255, 0),
                -1
            )

        annotated_frame = draw_statistics(
            annotated_frame,
            current_zone
        )

    # Teacher temporarily missing
    else:

        current_zone = "unknown"

        duration_tracker.update(
            current_zone,
            timestamp
        )

        annotated_frame = zone_detector.draw_zones(
            frame.copy()
        )

        annotated_frame = draw_statistics(
            annotated_frame,
            current_zone
        )

    display_frame = cv2.resize(
        annotated_frame,
        display_size
    )

    cv2.imshow(window_name, display_frame)

    # Pause for teacher selection
    if teacher_id is None and person_boxes:

        while teacher_id is None:

            key = cv2.waitKey(30) & 0xFF

            if key == ord("q"):
                break

        if teacher_id is None:
            break

    key = cv2.waitKey(1) & 0xFF

    if key == ord("r"):

        teacher_id = None
        duration_tracker.reset()

    elif key == ord("q"):
        break

cap.release()
cv2.destroyAllWindows()

# Final duration report
print("\n===== TEACHER MOVEMENT REPORT =====")

durations = duration_tracker.get_durations()
percentages = duration_tracker.get_percentages()

for zone, duration in durations.items():

    print(
        f"{zone}: "
        f"{duration:.2f}s "
        f"({percentages[zone]:.2f}%)"
    )

print(
    "\nTotal Observed Duration:",
    round(duration_tracker.get_total_duration(), 2),
    "seconds"
)