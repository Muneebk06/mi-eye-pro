import cv2
import torch
from pathlib import Path
from ultralytics import YOLO

ROOT = Path(__file__).resolve().parents[3]

MODEL_PATH = ROOT / "models/yolo11n.pt"

VIDEO_PATH = ROOT / (
    "dataset/student_videos/train/"
    "03_front_IMG_7404.mov"
)

# GPU verification
if not torch.cuda.is_available():
    raise RuntimeError("CUDA GPU is not available")

print("GPU:", torch.cuda.get_device_name(0))

# Load pretrained YOLO model
model = YOLO(str(MODEL_PATH))

# Find mobile phone class ID
phone_class = None

for class_id, class_name in model.names.items():

    if class_name == "cell phone":
        phone_class = class_id
        break

if phone_class is None:
    raise RuntimeError("Cell phone class not found")

print("Phone Class ID:", phone_class)
print("Inference Size: 1280")

# Open video
cap = cv2.VideoCapture(str(VIDEO_PATH))
cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 1)

if not cap.isOpened():
    raise RuntimeError("Unable to open video")

fps = cap.get(cv2.CAP_PROP_FPS)

if fps <= 0:
    raise RuntimeError("Invalid video FPS")

frame_number = 0

window_name = "High Resolution Phone Detection"

cv2.namedWindow(
    window_name,
    cv2.WINDOW_NORMAL
)

cv2.resizeWindow(window_name, 1280, 720)

while True:

    ret, frame = cap.read()

    if not ret:
        break

    timestamp = frame_number / fps
    frame_number += 1

    # High-resolution phone detection
    result = model.predict(
        frame,
        classes=[phone_class],
        conf=0.25,
        imgsz=1280,
        device=0,
        verbose=False
    )[0]

    phone_count = len(result.boxes)

    annotated_frame = frame.copy()

    # Draw detected mobile phones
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

    # Display phone count
    cv2.putText(
        annotated_frame,
        f"Phones Detected: {phone_count}",
        (20, 40),
        cv2.FONT_HERSHEY_SIMPLEX,
        1,
        (0, 255, 0),
        2
    )

    # Display video timestamp
    cv2.putText(
        annotated_frame,
        f"Time: {timestamp:.1f}s",
        (20, 80),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.8,
        (255, 255, 255),
        2
    )

    # Display inference resolution
    cv2.putText(
        annotated_frame,
        "Inference Size: 1280",
        (20, 120),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.8,
        (255, 255, 255),
        2
    )

    cv2.imshow(
        window_name,
        annotated_frame
    )

    key = cv2.waitKey(1) & 0xFF

    if key == ord("q"):
        break

cap.release()
cv2.destroyAllWindows()