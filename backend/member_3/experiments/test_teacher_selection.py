import cv2
import torch
from ultralytics import YOLO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

MODEL_PATH = ROOT / "models/yolo11n-pose.pt"
VIDEO_PATH = ROOT / "dataset/teacher_videos/train/03_board_naseer.mp4"

if not torch.cuda.is_available():
    raise RuntimeError("CUDA GPU is not available")

model = YOLO(str(MODEL_PATH))

cap = cv2.VideoCapture(str(VIDEO_PATH))
cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 1)

if not cap.isOpened():
    raise RuntimeError("Unable to open video")

teacher_id = None
person_boxes = []

display_scale = 1.0
window_name = "Teacher Selection"


# Select teacher using mouse
def select_teacher(event, x, y, flags, param):

    global teacher_id

    if event == cv2.EVENT_LBUTTONDOWN:

        if teacher_id is not None:
            return

        # Convert display coordinates to original coordinates
        x = x / display_scale
        y = y / display_scale

        matching_boxes = []

        for person_id, x1, y1, x2, y2 in person_boxes:

            if x1 <= x <= x2 and y1 <= y <= y2:

                area = (x2 - x1) * (y2 - y1)
                matching_boxes.append((area, person_id))

        if matching_boxes:

            teacher_id = min(matching_boxes)[1]

            print("Selected Teacher ID:", teacher_id)


cv2.namedWindow(window_name, cv2.WINDOW_AUTOSIZE)
cv2.setMouseCallback(window_name, select_teacher)

while True:

    ret, frame = cap.read()

    if not ret:
        break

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

    # Maintain original aspect ratio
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

    # No teacher selected yet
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

    # Teacher found
    elif teacher_index is not None:

        # Draw only selected teacher and pose
        annotated_frame = result[teacher_index].plot()

        cv2.putText(
            annotated_frame,
            f"Teacher ID: {teacher_id}",
            (20, 40),
            cv2.FONT_HERSHEY_SIMPLEX,
            1,
            (0, 255, 0),
            2
        )

    # Teacher temporarily missing
    else:

        annotated_frame = frame.copy()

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