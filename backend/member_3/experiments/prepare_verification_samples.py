import cv2
import torch
from pathlib import Path
from ultralytics import YOLO

ROOT = Path(__file__).resolve().parents[3]

MODEL_PATH = ROOT / "models/yolo11m.pt"

FRAMES_DIR = ROOT / "dataset/phone_frames"

OUTPUT_DIR = ROOT / (
    "dataset/member_3/phone_detection/"
    "verification_samples"
)

# Create output folders
for label in ["phone", "pen", "other", "uncertain"]:

    (OUTPUT_DIR / label).mkdir(
        parents=True,
        exist_ok=True
    )

if not torch.cuda.is_available():
    raise RuntimeError("CUDA GPU is not available")

model = YOLO(str(MODEL_PATH))

phone_class = next(
    i for i, name in model.names.items()
    if name == "cell phone"
)

# Find extracted images
images = sorted([
    path for path in FRAMES_DIR.rglob("*")
    if path.suffix.lower() in [
        ".jpg", ".jpeg", ".png"
    ]
])

print("Total frames:", len(images))

if not images:
    raise RuntimeError(
        f"No images found in {FRAMES_DIR}"
    )

print("P - Phone")
print("N - Pen")
print("O - Other object")
print("U - Uncertain")
print("S - Skip")
print("Q - Quit")

for image_path in images:

    frame = cv2.imread(str(image_path))

    if frame is None:
        continue

    height, width = frame.shape[:2]

    result = model.predict(
        frame,
        classes=[phone_class],
        conf=0.25,
        imgsz=1280,
        device=0,
        verbose=False
    )[0]

    for index, box in enumerate(result.boxes):

        x1, y1, x2, y2 = (
            box.xyxy[0].int().cpu().tolist()
        )

        confidence = float(box.conf[0].item())

        # Add context around the object
        pad_x = int((x2 - x1) * 0.15)
        pad_y = int((y2 - y1) * 0.15)

        cx1 = max(0, x1 - pad_x)
        cy1 = max(0, y1 - pad_y)

        cx2 = min(width, x2 + pad_x)
        cy2 = min(height, y2 + pad_y)

        crop = frame[cy1:cy2, cx1:cx2]

        if crop.size == 0:
            continue

        preview = frame.copy()

        cv2.rectangle(
            preview,
            (x1, y1),
            (x2, y2),
            (0, 255, 0),
            3
        )

        cv2.putText(
            preview,
            f"YOLO: {confidence:.2f}",
            (x1, max(y1 - 10, 20)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.7,
            (0, 255, 0),
            2
        )

        # Resize full-frame preview
        scale = min(
            1280 / width,
            720 / height,
            1.0
        )

        preview = cv2.resize(
            preview,
            (
                int(width * scale),
                int(height * scale)
            )
        )

        # Enlarge cropped object for inspection
        ch, cw = crop.shape[:2]

        crop_scale = 320 / max(ch, cw)

        enlarged = cv2.resize(
            crop,
            (
                max(1, int(cw * crop_scale)),
                max(1, int(ch * crop_scale))
            ),
            interpolation=cv2.INTER_CUBIC
        )

        cv2.imshow("Original Frame", preview)

        cv2.imshow("Object Crop", enlarged)

        key = cv2.waitKey(0) & 0xFF

        labels = {
            ord("p"): "phone",
            ord("n"): "pen",
            ord("o"): "other",
            ord("u"): "uncertain"
        }

        if key == ord("q"):

            cv2.destroyAllWindows()
            sys_exit = True
            break

        if key in labels:

            label = labels[key]

            filename = (
                f"{image_path.parent.name}_"
                f"{image_path.stem}_"
                f"{index}.jpg"
            )

            save_path = (
                OUTPUT_DIR / label / filename
            )

            cv2.imwrite(str(save_path), crop)

            print("Saved:", label, filename)

    else:
        continue

    break

cv2.destroyAllWindows()

print("\nVerification Dataset Summary")

for label in ["phone", "pen", "other", "uncertain"]:

    count = len(
        list((OUTPUT_DIR / label).glob("*.jpg"))
    )

    print(f"{label}: {count}")