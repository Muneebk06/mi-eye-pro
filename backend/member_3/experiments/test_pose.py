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

# Load pretrained pose model
model = YOLO(str(MODEL_PATH))

cap = cv2.VideoCapture(str(VIDEO_PATH))
cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 1)

if not cap.isOpened():
    raise RuntimeError("Unable to open video")

cv2.namedWindow("Pose Estimation", cv2.WINDOW_NORMAL)
cv2.resizeWindow("Pose Estimation", 1280, 720)

while True:

    ret, frame = cap.read()

    if not ret:
        break

    results = model.predict(
        frame,
        conf=0.25,
        imgsz=640,
        device=0,
        verbose=False
    )

    result = results[0]

    person_count = len(result.boxes)

    # Draw bounding boxes and pose skeletons
    annotated_frame = result.plot()

    cv2.putText(
        annotated_frame,
        f"Persons: {person_count}",
        (20, 40),
        cv2.FONT_HERSHEY_SIMPLEX,
        1,
        (0, 255, 0),
        2
    )

    cv2.imshow("Pose Estimation", annotated_frame)

    if cv2.waitKey(1) & 0xFF == ord("q"):
        break

cap.release()
cv2.destroyAllWindows()