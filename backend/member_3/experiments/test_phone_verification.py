import cv2
import torch
import time
from pathlib import Path
from PIL import Image, ImageOps
from ultralytics import YOLO

from torchvision.models import (
    mobilenet_v3_small,
    MobileNet_V3_Small_Weights
)

ROOT = Path(__file__).resolve().parents[3]

MODEL_PATH = ROOT / "models/yolo11m.pt"

VIDEO_PATH = ROOT / (
    "dataset/student_videos/train/"
    "03_front_IMG_7404.mov"
)

# GPU verification
if not torch.cuda.is_available():
    raise RuntimeError("CUDA GPU is not available")

device = "cuda:0"

print("GPU:", torch.cuda.get_device_name(0))

# Load YOLO detector
model = YOLO(str(MODEL_PATH))

phone_class = next(
    i for i, name in model.names.items()
    if name == "cell phone"
)

# Load pretrained image classifier
weights = MobileNet_V3_Small_Weights.DEFAULT

classifier = mobilenet_v3_small(
    weights=weights
).to(device)

classifier.eval()

transform = weights.transforms()

categories = weights.meta["categories"]


# Classify individual detected object
def classify_object(crop):

    rgb = cv2.cvtColor(
        crop,
        cv2.COLOR_BGR2RGB
    )

    image = Image.fromarray(rgb)

    # Preserve object aspect ratio
    image = ImageOps.pad(
        image,
        (256, 256),
        color=(114, 114, 114)
    )

    image_tensor = (
        transform(image)
        .unsqueeze(0)
        .to(device)
    )

    with torch.inference_mode():

        output = classifier(image_tensor)

        probabilities = torch.softmax(
            output[0],
            dim=0
        )

        scores, indices = torch.topk(
            probabilities,
            3
        )

    predictions = []

    for score, index in zip(scores, indices):

        label = categories[index.item()]

        confidence = score.item()

        predictions.append(
            (label, confidence)
        )

    return predictions


# Open video
cap = cv2.VideoCapture(str(VIDEO_PATH))

cap.set(
    cv2.CAP_PROP_ORIENTATION_AUTO,
    1
)

if not cap.isOpened():
    raise RuntimeError("Unable to open video")

fps = cap.get(cv2.CAP_PROP_FPS)

if fps <= 0:
    raise RuntimeError("Invalid video FPS")

frame_number = 0

window_name = "Phone Object Verification"

cv2.namedWindow(
    window_name,
    cv2.WINDOW_NORMAL
)

cv2.resizeWindow(
    window_name,
    1280,
    720
)

while True:

    ret, frame = cap.read()

    if not ret:
        break

    start_time = time.perf_counter()

    timestamp = frame_number / fps
    frame_number += 1

    height, width = frame.shape[:2]

    # Detect phone candidates
    result = model.predict(
        frame,
        classes=[phone_class],
        conf=0.25,
        imgsz=1280,
        device=0,
        verbose=False
    )[0]

    annotated = frame.copy()

    for box in result.boxes:

        x1, y1, x2, y2 = (
            box.xyxy[0].int().cpu().tolist()
        )

        yolo_conf = float(
            box.conf[0].item()
        )

        # Add small padding around object
        pad_x = int((x2 - x1) * 0.10)
        pad_y = int((y2 - y1) * 0.10)

        crop_x1 = max(0, x1 - pad_x)
        crop_y1 = max(0, y1 - pad_y)

        crop_x2 = min(width, x2 + pad_x)
        crop_y2 = min(height, y2 + pad_y)

        # Extract detected object
        crop = frame[
            crop_y1:crop_y2,
            crop_x1:crop_x2
        ]

        if crop.size == 0:
            continue

        # Secondary classification
        predictions = classify_object(crop)

        top_label, top_conf = predictions[0]

        # Experimental classification categories
        phone_labels = [
            "cellular telephone"
        ]

        pen_labels = [
            "ballpoint",
            "fountain pen"
        ]

        if top_label in phone_labels:

            status = "PHONE CANDIDATE"
            color = (0, 255, 0)

        elif top_label in pen_labels:

            status = "PEN CANDIDATE"
            color = (0, 0, 255)

        else:

            status = "UNCERTAIN"
            color = (0, 255, 255)

        # Draw object box
        cv2.rectangle(
            annotated,
            (x1, y1),
            (x2, y2),
            color,
            2
        )

        lines = [
            f"YOLO: {yolo_conf * 100:.1f}%",
            f"Class: {top_label}",
            f"Score: {top_conf * 100:.1f}%",
            status
        ]

        text_y = max(y1 - 80, 20)

        for line in lines:

            cv2.putText(
                annotated,
                line,
                (x1, text_y),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                color,
                2
            )

            text_y += 20

        # Print top 3 predictions for debugging
        print(f"\nTime: {timestamp:.2f}s")
        print(f"YOLO confidence: {yolo_conf:.3f}")

        for label, score in predictions:

            print(
                f"{label}: {score * 100:.1f}%"
            )

    elapsed = time.perf_counter() - start_time

    processing_fps = 1 / max(
        elapsed,
        0.000001
    )

    information = [
        f"Candidates: {len(result.boxes)}",
        f"Time: {timestamp:.1f}s",
        f"Processing FPS: {processing_fps:.1f}",
        "Detector: YOLO11m",
        "Verifier: MobileNetV3"
    ]

    y = 40

    for line in information:

        cv2.putText(
            annotated,
            line,
            (20, y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.8,
            (255, 255, 255),
            2
        )

        y += 35

    cv2.imshow(
        window_name,
        annotated
    )

    if cv2.waitKey(1) & 0xFF == ord("q"):
        break

cap.release()
cv2.destroyAllWindows()