import cv2
import torch
from ultralytics import YOLO
from pathlib import Path

# Project root directory
ROOT = Path(__file__).resolve().parents[3]

# Model and video paths
MODEL_PATH = ROOT / "models/yolo11n.pt"

VIDEO_PATH = ROOT / "dataset/teacher_videos/train/03_board_naseer.mp4"

# Check GPU
if not torch.cuda.is_available():
    raise RuntimeError("CUDA GPU is not available")

print("GPU:", torch.cuda.get_device_name(0))

# Load pretrained model
model = YOLO(str(MODEL_PATH))

# Open video
cap = cv2.VideoCapture(str(VIDEO_PATH))
cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 1)

if not cap.isOpened():
    raise RuntimeError("Unable to open video")

cv2.namedWindow("Person Detection", cv2.WINDOW_NORMAL)
cv2.resizeWindow("Person Detection", 1280, 720)

while True:

    ret, frame = cap.read()

    if not ret:
        break

    # Detect persons only
    results = model.predict(
        frame,
        classes=[0],
        conf=0.25,
        imgsz=640,
        device=0,
        verbose=False
    )

    person_count = len(results[0].boxes)

    # Draw bounding boxes
    annotated_frame = results[0].plot()

    # Display person count
    cv2.putText(
        annotated_frame,
        f"Persons: {person_count}",
        (20, 40),
        cv2.FONT_HERSHEY_SIMPLEX,
        1,
        (0, 255, 0),
        2
    )

    cv2.imshow("Person Detection", annotated_frame)

    if cv2.waitKey(1) & 0xFF == ord("q"):
        break

cap.release()
cv2.destroyAllWindows()