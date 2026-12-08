import cv2
import torch
import time
from pathlib import Path
from ultralytics import YOLO

ROOT = Path(__file__).resolve().parents[3]

MODEL_PATH = ROOT / "models/yolo11m.pt"

VIDEO_PATH = ROOT / (
    "dataset/student_videos/train/"
    "03_front_IMG_7404.mov"
)

# Verify GPU
if not torch.cuda.is_available():
    raise RuntimeError("CUDA GPU is not available")

print("GPU:", torch.cuda.get_device_name(0))

# Load pretrained medium model
model = YOLO(str(MODEL_PATH))

# Find phone class
phone_class = next(
    i for i, name in model.names.items()
    if name == "cell phone"
)

# Open video
cap = cv2.VideoCapture(str(VIDEO_PATH))
cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 1)

if not cap.isOpened():
    raise RuntimeError("Unable to open video")

fps = cap.get(cv2.CAP_PROP_FPS)

if fps <= 0:
    raise RuntimeError("Invalid video FPS")

frame_number = 0

window_name = "YOLO11m Phone Detection"

cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
cv2.resizeWindow(window_name, 1280, 720)

while True:

    ret, frame = cap.read()

    if not ret:
        break

    start_time = time.perf_counter()

    timestamp = frame_number / fps
    frame_number += 1

    # Phone detection using YOLO11m
    result = model.predict(
        frame,
        classes=[phone_class],
        conf=0.25,
        imgsz=1280,
        device=0,
        verbose=False
    )[0]

    annotated_frame = frame.copy()

    phone_count = len(result.boxes)

    for box in result.boxes:

        x1, y1, x2, y2 = (
            box.xyxy[0].int().cpu().tolist()
        )

        confidence = float(box.conf[0].item())

        cv2.rectangle(
            annotated_frame,
            (x1, y1),
            (x2, y2),
            (0, 255, 0),
            2
        )

        cv2.putText(
            annotated_frame,
            f"Phone: {confidence * 100:.1f}%",
            (x1, max(y1 - 10, 20)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.6,
            (0, 255, 0),
            2
        )

    # Processing speed
    elapsed = time.perf_counter() - start_time

    processing_fps = 1 / max(elapsed, 0.000001)

    lines = [
        f"Phones: {phone_count}",
        f"Time: {timestamp:.1f}s",
        f"Processing FPS: {processing_fps:.1f}",
        "Model: YOLO11m",
        "Inference Size: 1280"
    ]

    y = 40

    for line in lines:

        cv2.putText(
            annotated_frame,
            line,
            (20, y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.8,
            (0, 255, 0),
            2
        )

        y += 35

    cv2.imshow(window_name, annotated_frame)

    key = cv2.waitKey(1) & 0xFF

    if key == ord("q"):
        break

cap.release()
cv2.destroyAllWindows()