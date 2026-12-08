import cv2
import torch
from ultralytics import YOLO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

MODEL_PATH = ROOT / "models/yolo11n-pose.pt"

VIDEO_PATH = ROOT / "dataset/teacher_videos/train/03_board_naseer.mp4"

if not torch.cuda.is_available():
    raise RuntimeError("CUDA GPU is not available")

print("GPU:", torch.cuda.get_device_name(0))

# Load pose model
model = YOLO(str(MODEL_PATH))

# Open video
cap = cv2.VideoCapture(str(VIDEO_PATH))
cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 1)

if not cap.isOpened():
    raise RuntimeError("Unable to open video")

cv2.namedWindow("Person Tracking", cv2.WINDOW_NORMAL)
cv2.resizeWindow("Person Tracking", 1280, 720)

while True:

    ret, frame = cap.read()

    if not ret:
        break

    # Detect poses and track persons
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

    # Draw bounding boxes, skeletons and IDs
    annotated_frame = result.plot()

    # Get active tracking IDs
    track_ids = []

    if result.boxes.id is not None:
        track_ids = result.boxes.id.int().cpu().tolist()

    cv2.putText(
        annotated_frame,
        f"Tracked Persons: {len(track_ids)}",
        (20, 40),
        cv2.FONT_HERSHEY_SIMPLEX,
        1,
        (0, 255, 0),
        2
    )

    cv2.imshow("Person Tracking", annotated_frame)

    if cv2.waitKey(1) & 0xFF == ord("q"):
        break

cap.release()
cv2.destroyAllWindows()