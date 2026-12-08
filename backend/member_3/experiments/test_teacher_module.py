import cv2
import torch
import sys
import json
from pathlib import Path
from ultralytics import YOLO

ROOT = Path(__file__).resolve().parents[3]

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1])
)

from teacher_tracking.teacher_board_tracker import TeacherBoardTracker


MODEL_PATH = ROOT / "models/yolo11n-pose.pt"

VIDEO_PATH = ROOT / (
    "dataset/teacher_videos/test/"
    "test_03_board_podium_IMG_7410.mov"
)

CONFIG_PATH = ROOT / (
    "dataset/member_3/teacher_tracking/calibration/"
    "test_03_board_podium_IMG_7410_zones.json"
)

# GPU verification
if not torch.cuda.is_available():
    raise RuntimeError("CUDA GPU is not available")

print("GPU:", torch.cuda.get_device_name(0))

# Initialize model and teacher module
model = YOLO(str(MODEL_PATH))

teacher_tracker = TeacherBoardTracker(CONFIG_PATH)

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

window_name = "My Eye Pro - Teacher Monitor"


# Mouse-based teacher selection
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

        teacher_tracker.reset()

        print("Selected Teacher:", teacher_id)


# Draw activity statistics
def draw_statistics(frame, data):

    durations = data["zone_durations"]

    lines = [
        f"Teacher ID: {data['person_id']}",
        f"Zone: {data['current_zone']}",
        f"Board: {data['board_status']}",
        "",
        f"Whiteboard: {durations['whiteboard_area']:.1f}s",
        f"Podium: {durations['podium_area']:.1f}s",
        f"Students: {durations['student_area']:.1f}s",
        f"Other: {durations['other']:.1f}s",
        f"Unknown: {durations['unknown']:.1f}s",
        f"Overlap: {durations['overlapping_zones']:.1f}s",
        "",
        f"Total: {data['total_duration']:.1f}s"
    ]

    overlay = frame.copy()

    cv2.rectangle(
        overlay,
        (10, 10),
        (580, 390),
        (0, 0, 0),
        -1
    )

    frame = cv2.addWeighted(
        overlay, 0.7,
        frame, 0.3,
        0
    )

    y = 40

    for line in lines:

        color = (255, 255, 255)

        if line.startswith("Board:"):

            if data["board_usage"] is True:
                color = (0, 255, 0)

            elif data["board_usage"] is None:
                color = (0, 255, 255)

        cv2.putText(
            frame,
            line,
            (25, y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.7,
            color,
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

    timestamp = frame_number / fps

    frame_number += 1

    # YOLO pose estimation and tracking
    result = model.track(
        frame,
        persist=True,
        tracker="botsort.yaml",
        conf=0.25,
        imgsz=640,
        device=0,
        verbose=False
    )[0]

    person_boxes = []
    ids = []

    if result.boxes.id is not None:

        boxes = result.boxes.xyxy.cpu().numpy()
        ids = result.boxes.id.int().cpu().tolist()

        for i in range(len(ids)):

            x1, y1, x2, y2 = boxes[i]

            person_boxes.append(
                (ids[i], x1, y1, x2, y2)
            )

    # Display dimensions
    height, width = frame.shape[:2]

    scale = min(
        1280 / width,
        720 / height,
        1.0
    )

    display_size = (
        int(width * scale),
        int(height * scale)
    )

    scale_x = display_size[0] / width
    scale_y = display_size[1] / height

    # Select teacher
    if teacher_id is None:

        annotated = result.plot()

        cv2.putText(
            annotated,
            "Click on the teacher",
            (20, 40),
            cv2.FONT_HERSHEY_SIMPLEX,
            1,
            (0, 255, 255),
            2
        )

        cv2.imshow(
            window_name,
            cv2.resize(annotated, display_size)
        )

        if person_boxes:

            while teacher_id is None:

                key = cv2.waitKey(30) & 0xFF

                if key == ord("q"):
                    break

            if teacher_id is None:
                break

        else:

            if cv2.waitKey(1) & 0xFF == ord("q"):
                break

            continue

    # Extract selected teacher information
    bbox = None
    pose = None

    annotated = frame.copy()

    if teacher_id in ids:

        index = ids.index(teacher_id)

        bbox = (
            result.boxes.xyxy[index]
            .cpu()
            .numpy()
        )

        if result.keypoints is not None:

            pose = (
                result.keypoints.data[index]
                .cpu()
                .numpy()
            )

        annotated = result[index].plot()

    # Execute complete teacher module
    data = teacher_tracker.update(
        teacher_id,
        bbox,
        pose,
        frame,
        timestamp
    )

    # Draw calibrated zones
    annotated = teacher_tracker.draw_zones(
        annotated
    )

    # Draw position marker
    if data["position"] is not None:

        cv2.circle(
            annotated,
            data["position"],
            10,
            (0, 255, 0),
            -1
        )

    # Draw combined statistics
    annotated = draw_statistics(
        annotated,
        data
    )

    display = cv2.resize(
        annotated,
        display_size
    )

    cv2.imshow(window_name, display)

    key = cv2.waitKey(1) & 0xFF

    if key == ord("r"):

        teacher_id = None
        teacher_tracker.reset()

    elif key == ord("q"):

        break

cap.release()
cv2.destroyAllWindows()

# Generate final summary
summary = teacher_tracker.get_summary()

print("\n===== TEACHER ACTIVITY REPORT =====")

print(json.dumps(summary, indent=4))