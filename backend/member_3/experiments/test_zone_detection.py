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

# GPU verification
if not torch.cuda.is_available():
    raise RuntimeError("CUDA GPU is not available")

print("GPU:", torch.cuda.get_device_name(0))

# Load model and zone detector
model = YOLO(str(MODEL_PATH))
zone_detector = ZoneDetector(CONFIG_PATH)

# Open video
cap = cv2.VideoCapture(str(VIDEO_PATH))
cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 1)

if not cap.isOpened():
    raise RuntimeError("Unable to open video")

teacher_id = None
person_boxes = []

scale_x = 1.0
scale_y = 1.0

window_name = "Teacher Zone Detection"


# Mouse-based teacher selection
def select_teacher(event, x, y, flags, param):

    global teacher_id

    if event == cv2.EVENT_LBUTTONDOWN:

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

            print("Selected Teacher:", teacher_id)


cv2.namedWindow(window_name, cv2.WINDOW_AUTOSIZE)
cv2.setMouseCallback(window_name, select_teacher)

while True:

    ret, frame = cap.read()

    if not ret:
        break

    # Pose estimation + person tracking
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

    # Extract tracked persons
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

    # No teacher selected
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

    # Selected teacher detected
    elif teacher_index is not None:

        annotated_frame = result[teacher_index].plot()

        # Extract teacher pose
        pose = None

        if result.keypoints is not None:

            pose = (
                result.keypoints.data[teacher_index]
                .cpu()
                .numpy()
            )

        # Extract teacher bounding box
        bbox = (
            result.boxes.xyxy[teacher_index]
            .cpu()
            .numpy()
        )

        # Occlusion-aware position estimation
        position, position_source = (
            zone_detector.get_position(pose, bbox)
        )

        # Detect current zone
        current_zone = zone_detector.detect_zone(
            position,
            frame
        )

        # Draw zone polygons
        annotated_frame = zone_detector.draw_zones(
            annotated_frame
        )

        # Draw position marker
        if position is not None:

            # Green for ankle-based position
            # Yellow for estimated position
            if position_source == "shoulder_midpoint":
                marker_color = (0, 255, 0)
            else:
                marker_color = (0, 255, 255)

            cv2.circle(
                annotated_frame,
                position,
                10,
                marker_color,
                -1
            )

        # Display teacher ID
        cv2.putText(
            annotated_frame,
            f"Teacher ID: {teacher_id}",
            (20, 40),
            cv2.FONT_HERSHEY_SIMPLEX,
            1,
            (0, 255, 0),
            2
        )

        # Display current zone
        cv2.putText(
            annotated_frame,
            f"Zone: {current_zone}",
            (20, 85),
            cv2.FONT_HERSHEY_SIMPLEX,
            1,
            (0, 255, 255),
            2
        )

        # Display position estimation source
        cv2.putText(
            annotated_frame,
            f"Position: {position_source}",
            (20, 130),
            cv2.FONT_HERSHEY_SIMPLEX,
            1,
            (0, 255, 255),
            2
        )

    # Teacher temporarily lost
    else:

        annotated_frame = zone_detector.draw_zones(
            frame.copy()
        )

        cv2.putText(
            annotated_frame,
            "Teacher temporarily lost",
            (20, 40),
            cv2.FONT_HERSHEY_SIMPLEX,
            1,
            (0, 0, 255),
            2
        )

    display_frame = cv2.resize(
        annotated_frame,
        display_size
    )

    cv2.imshow(window_name, display_frame)

    # Pause until teacher is selected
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

    elif key == ord("q"):
        break

cap.release()
cv2.destroyAllWindows()