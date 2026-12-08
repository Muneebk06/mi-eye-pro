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

from teacher_tracking.board_detector import BoardDetector
from teacher_tracking.board_activity_tracker import BoardActivityTracker


MODEL_PATH = ROOT / "models/yolo11n-pose.pt"

VIDEO_PATH = ROOT / (
    "dataset/teacher_videos/train/"
    "03_board_naseer.mp4"
)

CONFIG_PATH = ROOT / (
    "dataset/member_3/teacher_tracking/calibration/"
    "03_board_naseer_zones.json"
)

# GPU verification
if not torch.cuda.is_available():
    raise RuntimeError("CUDA GPU is not available")

print("GPU:", torch.cuda.get_device_name(0))

# Initialize model and detectors
model = YOLO(str(MODEL_PATH))

board_detector = BoardDetector(CONFIG_PATH)

activity_tracker = BoardActivityTracker(
    confirmation_time=1.0
)

# Open video
cap = cv2.VideoCapture(str(VIDEO_PATH))
cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 1)

if not cap.isOpened():
    raise RuntimeError("Unable to open video")

# Video FPS and frame counter
fps = cap.get(cv2.CAP_PROP_FPS)

if fps <= 0:
    raise RuntimeError("Invalid video FPS")

frame_number = 0

teacher_id = None
person_boxes = []

scale_x = 1.0
scale_y = 1.0

window_name = "Whiteboard Usage Detection"


# Select teacher using mouse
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

        activity_tracker.reset()

        print("Selected Teacher:", teacher_id)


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

    # Calculate video timestamp
    timestamp = frame_number / fps
    frame_number += 1

    # Pose estimation and person tracking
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

    # Extract tracking IDs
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

    # Calculate display size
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

    raw_status = "unknown"
    status = "unknown"

    # Teacher not selected
    if teacher_id is None:

        annotated_frame = result.plot()

        status = "Click on teacher"

    # Selected teacher detected
    elif teacher_index is not None:

        annotated_frame = result[teacher_index].plot()

        pose = None

        if result.keypoints is not None:

            pose = (
                result.keypoints.data[teacher_index]
                .cpu()
                .numpy()
            )

        # Frame-level interaction detection
        raw_status = board_detector.detect(
            pose,
            frame
        )

        # Temporal confirmation
        status = activity_tracker.update(
            raw_status,
            timestamp
        )

    # Teacher temporarily lost
    else:

        annotated_frame = frame.copy()

        activity_tracker.reset()

        status = "Teacher lost"

    # Draw physical board surface
    polygon = board_detector.get_board_polygon(frame)

    overlay = annotated_frame.copy()

    cv2.fillPoly(
        overlay,
        [polygon],
        (255, 0, 180)
    )

    annotated_frame = cv2.addWeighted(
        overlay, 0.12,
        annotated_frame, 0.88,
        0
    )

    cv2.polylines(
        annotated_frame,
        [polygon],
        True,
        (255, 0, 180),
        2
    )

    # Status color
    if status == "board_usage_detected":

        color = (0, 255, 0)

    elif status == "checking_interaction":

        color = (0, 255, 255)

    elif status == "no_interaction_evidence":

        color = (255, 255, 255)

    else:

        color = (0, 165, 255)

    # Display teacher ID
    cv2.putText(
        annotated_frame,
        f"Teacher ID: {teacher_id}",
        (20, 40),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.8,
        (0, 255, 0),
        2
    )

    # Display confirmed activity status
    cv2.putText(
        annotated_frame,
        f"Board: {status}",
        (20, 80),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.8,
        color,
        2
    )

    # Display raw detector status
    cv2.putText(
        annotated_frame,
        f"Raw: {raw_status}",
        (20, 115),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.6,
        (255, 255, 255),
        2
    )

    # Display video timestamp
    cv2.putText(
        annotated_frame,
        f"Time: {timestamp:.1f}s",
        (20, 145),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.6,
        (255, 255, 255),
        2
    )

    display_frame = cv2.resize(
        annotated_frame,
        display_size
    )

    cv2.imshow(
        window_name,
        display_frame
    )

    # Pause until teacher is selected
    if teacher_id is None and person_boxes:

        while teacher_id is None:

            key = cv2.waitKey(30) & 0xFF

            if key == ord("q"):
                break

        if teacher_id is None:
            break

    key = cv2.waitKey(1) & 0xFF

    # Reset teacher selection
    if key == ord("r"):

        teacher_id = None
        activity_tracker.reset()

    elif key == ord("q"):
        break

cap.release()
cv2.destroyAllWindows()