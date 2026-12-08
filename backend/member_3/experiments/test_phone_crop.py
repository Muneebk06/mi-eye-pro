import cv2
import torch
import numpy as np
import time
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

# Load pretrained model
model = YOLO(str(MODEL_PATH))

# Find class IDs
person_class = next(
    i for i, name in model.names.items()
    if name == "person"
)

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

window_name = "Student Crop Phone Detection"

cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
cv2.resizeWindow(window_name, 1280, 720)

while True:

    ret, frame = cap.read()

    if not ret:
        break

    start_time = time.perf_counter()

    timestamp = frame_number / fps
    frame_number += 1

    height, width = frame.shape[:2]

    annotated_frame = frame.copy()

    # Step 1: Detect all persons
    person_result = model.predict(
        frame,
        classes=[person_class],
        conf=0.25,
        imgsz=640,
        device=0,
        verbose=False
    )[0]

    crops = []
    crop_coordinates = []

    phone_boxes = []
    phone_confidences = []

    # Step 2: Crop individual persons
    for box in person_result.boxes:

        x1, y1, x2, y2 = (
            box.xyxy[0].int().cpu().tolist()
        )

        person_width = x2 - x1
        person_height = y2 - y1

        # Add 10% padding
        pad_x = int(person_width * 0.10)
        pad_y = int(person_height * 0.10)

        crop_x1 = max(0, x1 - pad_x)
        crop_y1 = max(0, y1 - pad_y)

        crop_x2 = min(width, x2 + pad_x)
        crop_y2 = min(height, y2 + pad_y)

        # Extract person crop
        crop = frame[
            crop_y1:crop_y2,
            crop_x1:crop_x2
        ]

        if crop.size == 0:
            continue

        crops.append(crop.copy())

        crop_coordinates.append(
            (crop_x1, crop_y1)
        )

        # Draw person bounding box
        cv2.rectangle(
            annotated_frame,
            (x1, y1),
            (x2, y2),
            (255, 150, 0),
            1
        )

    # Step 3: Detect phones in person crops
    # Process in small batches to control GPU memory
    batch_size = 8

    for start in range(0, len(crops), batch_size):

        batch = crops[start:start + batch_size]

        phone_results = model.predict(
            batch,
            classes=[phone_class],
            conf=0.25,
            imgsz=640,
            device=0,
            verbose=False
        )

        for index, result in enumerate(phone_results):

            offset_x, offset_y = (
                crop_coordinates[start + index]
            )

            for phone_box in result.boxes:

                px1, py1, px2, py2 = (
                    phone_box.xyxy[0]
                    .int()
                    .cpu()
                    .tolist()
                )

                confidence = float(
                    phone_box.conf[0].item()
                )

                # Convert crop coordinates
                # back to original frame coordinates
                px1 += offset_x
                py1 += offset_y

                px2 += offset_x
                py2 += offset_y

                phone_boxes.append([
                    px1,
                    py1,
                    px2 - px1,
                    py2 - py1
                ])

                phone_confidences.append(
                    confidence
                )

    # Step 4: Remove overlapping duplicate detections
    selected_indices = []

    if phone_boxes:

        indices = cv2.dnn.NMSBoxes(
            phone_boxes,
            phone_confidences,
            0.25,
            0.40
        )

        if len(indices) > 0:

            selected_indices = (
                np.asarray(indices)
                .flatten()
                .tolist()
            )

    # Step 5: Draw final phone detections
    for index in selected_indices:

        x, y, w, h = phone_boxes[index]

        confidence = phone_confidences[index]

        cv2.rectangle(
            annotated_frame,
            (x, y),
            (x + w, y + h),
            (0, 255, 0),
            2
        )

        cv2.putText(
            annotated_frame,
            f"Phone: {confidence * 100:.1f}%",
            (x, max(y - 10, 20)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.6,
            (0, 255, 0),
            2
        )

    # Calculate processing FPS
    elapsed = time.perf_counter() - start_time

    processing_fps = 1 / max(elapsed, 0.000001)

    # Display statistics
    lines = [
        f"Persons: {len(crops)}",
        f"Phones: {len(selected_indices)}",
        f"Time: {timestamp:.1f}s",
        f"Processing FPS: {processing_fps:.1f}",
        "Mode: Person Crop Detection"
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

    cv2.imshow(
        window_name,
        annotated_frame
    )

    key = cv2.waitKey(1) & 0xFF

    if key == ord("q"):
        break

cap.release()
cv2.destroyAllWindows()