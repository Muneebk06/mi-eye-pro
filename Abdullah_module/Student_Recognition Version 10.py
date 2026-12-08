"""
student_recognition.py  (Version 10)
========================================================================
My Eye Pro - Roster-Driven Enrollment + Frame-Sampled Attendance
             (a student must be seen in at least MIN_PRESENT_FRAMES frames)

WHAT THIS DOES
--------------
1. Loads ROSTER_CSV_PATH ONCE at the start - it's the single source of
   truth for every student's ARID number.
2. Connects to the MEyePro database (SQL Server).
3. Scans STUDENTS_DIR (one subfolder per student). For every photo whose
   embedding is NOT in the database yet, it calculates the face embedding
   and SAVES it in the student_face_photos table. Photos that are already
   saved are skipped - nothing is recalculated for them.
4. LOADS every saved embedding back FROM THE DATABASE and enrolls the
   students from those. From here on the program works exactly like
   Version 08.
5. Trains a classifier on the enrolled students' face embeddings.
6. Extracts one frame every FRAME_INTERVAL_SECONDS into "frames/" and
   runs recognition ONLY on those sampled frames.
7. Marks attendance: Present if a student's ARID was recognized in at
   least MIN_PRESENT_FRAMES sampled frames, Absent otherwise - written to
   ATTENDANCE_REPORT_PATH together with the number of frames seen.

NEW IN VERSION 10 - MINIMUM FRAMES RULE
----------------------------------------
Version 09 marked a student Present as soon as the face was recognized in
ONE sampled frame. Version 10 counts the sampled frames each student was
recognized in and marks them Present only when that count reaches
MIN_PRESENT_FRAMES (default 6). The frames do NOT have to be consecutive:
a student seen in frames 1, 3, 5, 7, 9 and 10 counts as 6. Fewer than 6
frames = Absent, even though the student was seen.

  - process_frames_folder() now returns {arid_no: frames seen} instead of
    just the set of ARIDs.
  - attendance_report.csv gains a "frames_seen" column (0 for students who
    were never recognized).
  - With FRAME_INTERVAL_SECONDS = 10 and a 100-second video there are only
    10 sampled frames, so 6 means "seen in more than half of them". Keep
    MIN_PRESENT_FRAMES in step with how many frames a lecture produces.

VERSION 09 - EMBEDDINGS IN THE DATABASE
----------------------------------------
Version 08 saved the embeddings in a file (student_embeddings.pkl).
Version 09 saves them in the MEyePro DATABASE instead, in the table that
already belongs to each student's face photos. The .pkl file is not used
any more (you can delete it). Everything else is identical to Version 08.

  FIRST RUN   photos -> embeddings calculated -> saved in the database
  NEXT RUNS   embeddings loaded from the database -> straight to work
              (no photo is read and no embedding is recalculated)

  Table used : student_face_photos   (one row per photo, max 4 per student)
      UserID            which student (from the students table)
      PhotoNo           photo 1, 2, 3 or 4
      PhotoPath         where the photo file is
      Embedding         the photo's face embedding
      FlippedEmbedding  the embedding of the same photo mirrored

  An embedding is 512 decimal numbers (float32). It is stored as raw
  bytes (512 x 4 = 2048 bytes) with embedding_to_bytes() and turned back
  into numbers with bytes_to_embedding(). Nothing is lost on the way, so
  recognition results are identical to calculating them fresh.

  Things worth knowing:
  - You added a NEW photo or a NEW student folder? Just run again - only
    the new photos are calculated and saved.
  - You REPLACED a photo but kept the same file name? The program cannot
    see that, so set REBUILD_EMBEDDINGS = True for one run. That deletes
    the saved embeddings of the students in STUDENTS_DIR and saves fresh
    ones. Set it back to False afterwards. (Version 08 noticed a replaced
    photo by itself from the file's size and date; the database stores
    only the photo's path, so here you have to say it.)
  - The database allows 4 photos per student (PhotoNo 1 to 4), so only
    the first MAX_PHOTOS_PER_STUDENT photos of a folder are used (sorted
    by file name). Extra photos are ignored with a warning.
  - If STUDENTS_DIR does not exist at all, step 3 is skipped and the
    program runs purely from the embeddings already in the database.
  - A roster student who has no row in the students table yet cannot own
    photos (foreign key rule). With AUTO_REGISTER_MISSING_STUDENTS = True
    the program creates a PLACEHOLDER account for them: Status
    'Inactive', no usable password, section 'UNASSIGNED'. Fill in the
    real details later from the admin side. Set it to False if you would
    rather have such students skipped with a warning.

DATABASE SETUP (do this once)
-----------------------------
1. Create the tables by running  Backend/Database/MEyePro_Create_Tables.sql
2. Check DB_SERVER and DB_NAME in the CONFIG block below.
The connection uses your Windows login (Trusted_Connection), so there is
no username or password in this file.

ACCURACY FEATURES KEPT FROM EARLIER VERSIONS
---------------------------------------------
  (a) The SVM only picks WHICH student an embedding belongs to (a hard
      decision). The confidence you see and threshold against is the
      cosine similarity between the face and that student's own
      embedding centroid - the metric ArcFace embeddings are designed to
      be judged by. (The SVM's predict_proba() is unreliable with only a
      few photos per student, so it is not used.)
  (b) Faces that are too blurry (Laplacian variance below
      MIN_BLUR_VARIANCE) are labeled "Low quality" and skipped instead of
      being forced into a wrong "Unknown".
  (c) Every enrollment photo is also used horizontally flipped, which
      doubles the training samples per student.
  (d) Only faces inside the Region of Interest are recognized (below).

FRONT-ROWS-ONLY RECOGNITION
----------------------------
Recognition is restricted to a configurable Region of Interest (ROI)
within the frame - only faces whose center falls inside it are
considered at all; everyone else in the frame is ignored entirely.
Tune ROI_Y_MIN_RATIO / ROI_Y_MAX_RATIO / ROI_X_*_RATIO below by eye:

  1. Run the script once with the defaults.
  2. Open an image from "annotated_frames/" - the ROI is drawn as a
     highlighted rectangle labeled "RECOGNITION ZONE".
  3. Adjust the ratios so that rectangle tightly covers just the front
     2 rows in YOUR camera's framing, then re-run.

The defaults assume a front-of-room camera where the closest (front-
row) students appear largest and lowest in the frame - adjust if your
setup differs (e.g. a back-of-room camera would need the opposite:
a band near the TOP of the frame instead).

MOOD ANALYSIS - REMOVED
-----------------------
An earlier build of this version also read a facial expression ("mood")
for every recognized student. That part has been taken out: the module
now does face detection, recognition and attendance only.
attendance_report.csv has just the roster columns plus "status", and no
class_mood_summary.json is written any more.

USED BY THE VIDEO TRACKING SERVER
----------------------------------
video_tracking_server/ (next to this file) imports THIS version and calls
the same functions the __main__ block below calls. process_frames_folder()
can hand back every recognized face (frame, ARID, confidence, box) through
its detections_out argument - the server saves those in the database, and
the frames-seen count goes into attendance.DetectedCount.

FOLDER LAYOUT EXPECTED
-----------------------
students/
    Ali Raza/
        img1.jpg
        img2.jpg
    Ahmed Khan/
        photo1.png
        photo2.png

Folder name = student name, and MUST match a "name" entry in
roster.csv (matching ignores case and extra whitespace). Up to 4 clear,
well-lit photos per student, from slightly different angles.

ROSTER CSV EXPECTED
--------------------
Must have BOTH a "name" and an "arid_no" column:

    name,arid_no
    Ali Raza,2023-ARID-4821
    Ahmed Khan,2023-ARID-7790

MODEL CHOICE (best accuracy)
-----------------------------
- Face detection + embedding: InsightFace's "buffalo_l" pack - SCRFD
  detector + ArcFace (ResNet-100) recognizer, loaded with
  allowed_modules=["detection", "recognition"] so the 3D/2D landmark
  and gender/age sub-models never load.
- Classifier: a linear SVM (scikit-learn) trained on every enrolled
  student's embeddings (including flipped copies) - picks WHICH
  student; confidence is then cosine similarity to that student's
  centroid - see (a) above for why.

INSTALL
-------
pip install insightface onnxruntime-gpu opencv-python numpy scikit-learn pyodbc
(use plain onnxruntime instead of onnxruntime-gpu if you don't have a
CUDA GPU, and pass use_gpu=False to build_face_model)

pyodbc is the new one in this version - it lets Python talk to SQL Server.
Install it in the SAME environment (venv) you run this file with.

CONFIGURE & RUN
----------------
Edit the CONFIG block below (DB_* and ROI_* especially), then:
    python student_recognition.py
========================================================================
"""

from __future__ import annotations

import csv
import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import cv2
import numpy as np
import pyodbc                                   # NEW in Version 09 — talks to SQL Server
from insightface.app import FaceAnalysis
from sklearn.svm import SVC

# ------------------------------------------------------------------ #
# CONFIG — edit these for your setup
# ------------------------------------------------------------------ #

# --- Database (NEW in Version 09) ---
DB_SERVER = r"DESKTOP-7SLFMI8\SQLEXPRESS"       # your SQL Server name, exactly as you type it in SSMS
DB_NAME = "MEyePro"                            # the database that holds the MyEyePro tables
DB_DRIVER = "ODBC Driver 17 for SQL Server"    # installed together with SQL Server / SSMS

MAX_PHOTOS_PER_STUDENT = 4                     # the student_face_photos table allows PhotoNo 1 to 4
REBUILD_EMBEDDINGS = False                     # True = delete the saved embeddings of the students in
                                               # STUDENTS_DIR and calculate them again (use it for ONE
                                               # run after replacing a photo, then set it back to False)

# Used ONLY when a roster student has no row in the students table yet.
AUTO_REGISTER_MISSING_STUDENTS = True          # True = create a placeholder account so photos can be saved
PLACEHOLDER_SECTION_NAME = "UNASSIGNED"        # section given to placeholder students
PLACEHOLDER_TEXT = "N/A"                       # stands in for Discipline / Session / Program

STUDENTS_DIR = "students"                      # folder of student photos, one subfolder per student
VIDEO_PATH = "lecture.mp4"                     # input video to process

FRAMES_DIR = "frames"                          # sampled frames are saved here
ANNOTATED_FRAMES_DIR = "annotated_frames"      # same frames, with recognition boxes drawn, saved here
FRAME_INTERVAL_SECONDS = 10                    # change to 600 for a 10-minute interval on a 60-min lecture

ROSTER_CSV_PATH = "roster.csv"                 # source of truth: name -> arid_no
ATTENDANCE_REPORT_PATH = "attendance_report.csv"  # output: roster + Present/Absent + frames_seen

MIN_PRESENT_FRAMES = 6                         # NEW in Version 10: a student is Present only when recognized
                                               # in at least this many sampled frames (not necessarily in a row)

RECOGNITION_LOG_PATH = "recognition_log.jsonl"  # one line per recognized face, per sampled frame

DET_SIZE = (640, 640)               # detector input size — raise (e.g. (960,960)) if even front-row
                                     # faces are coming out small/blurry; slower per frame though

# --- Region of Interest: only faces centered inside this box are recognized ---
# Ratios of frame width/height (0.0-1.0). Tune by checking annotated_frames/
# output — see "FRONT-ROWS-ONLY RECOGNITION" in the module docstring above.
ROI_X_MIN_RATIO = 0.00
ROI_X_MAX_RATIO = 1.00
ROI_Y_MIN_RATIO = 0.25    # front rows assumed to start a bit below vertical-middle...
ROI_Y_MAX_RATIO = 1.00     # ...and extend to the bottom of the frame (closest/largest faces)

MIN_BLUR_VARIANCE = 30.0   # Laplacian-variance sharpness floor; lower = more permissive.
                            # If too many real faces get skipped as "Low quality", lower this.
                            # If you're still seeing blurry faces forced into Unknown, raise it.

SVM_KERNEL = "linear"               # classifier picks WHICH student (hard prediction, no proba)
COSINE_THRESHOLD = 0.42             # confidence gate — cosine similarity to the predicted
                                     # student's own centroid. This is now the ONLY threshold
                                     # that matters for accept/reject — check RECOGNITION_LOG_PATH
                                     # after a run and raise/lower this based on what you see.

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("student_recognition")


def build_face_model(use_gpu: bool = True) -> FaceAnalysis:
    providers = ["CUDAExecutionProvider", "CPUExecutionProvider"] if use_gpu else ["CPUExecutionProvider"]
    # allowed_modules skips 3D landmarks, 2D landmarks, and gender/age estimators
    model = FaceAnalysis(
        name="buffalo_l",
        providers=providers,
        allowed_modules=["detection", "recognition"]
    )
    model.prepare(ctx_id=0 if use_gpu else -1, det_size=DET_SIZE)
    logger.info("Loaded InsightFace buffalo_l (detection + recognition only)")
    return model


def normalize_name(name: str) -> str:
    """Case/whitespace-insensitive key used to match a folder name to a roster row."""
    return " ".join(name.strip().lower().split())


# ------------------------------------------------------------------ #
# Roster — the single source of truth for ARID numbers
# ------------------------------------------------------------------ #

def load_roster(roster_csv_path: str) -> Tuple[List[dict], Dict[str, str]]:
    """Loads roster.csv once. Returns (raw_rows, name_lookup) where name_lookup
    maps a normalized name -> arid_no, used to assign ARIDs during enrollment.
    raw_rows is reused later, unchanged, for the attendance output."""
    roster_path = Path(roster_csv_path)
    if not roster_path.exists():
        raise FileNotFoundError(f"Roster CSV not found: {roster_csv_path}")

    with open(roster_path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            raise ValueError(f"'{roster_csv_path}' appears to be empty.")
        name_col = next((fn for fn in reader.fieldnames if fn.strip().lower() == "name"), None)
        arid_col = next((fn for fn in reader.fieldnames if fn.strip().lower() == "arid_no"), None)
        if name_col is None or arid_col is None:
            raise ValueError(
                f"'{roster_csv_path}' must have both a 'name' and an 'arid_no' column. "
                f"Found columns: {reader.fieldnames}"
            )
        rows = list(reader)

    lookup: Dict[str, str] = {}
    for row in rows:
        key = normalize_name(row.get(name_col, ""))
        arid = (row.get(arid_col) or "").strip()
        if not key or not arid:
            continue
        if key in lookup and lookup[key] != arid:
            logger.warning("Duplicate name '%s' in roster with different ARIDs — keeping the first one.", row.get(name_col))
            continue
        lookup[key] = arid

    logger.info("Loaded roster: %d row(s), %d usable name->arid_no entries", len(rows), len(lookup))
    return rows, lookup


# ------------------------------------------------------------------ #
# Enrolled student + in-memory store
# ------------------------------------------------------------------ #

@dataclass
class EnrolledStudent:
    identity_id: str
    name: str
    arid_no: str
    angle_embeddings: List[np.ndarray]   # every usable embedding found, INCLUDING flipped copies
    centroid: np.ndarray                 # mean, re-normalised — used for the cosine confidence check
    user_id: Optional[int] = None        # the student's UserID in the database (NEW in Version 09)


class FaceMemoryStore:
    def __init__(self):
        self.students: Dict[str, EnrolledStudent] = {}
        self._next_index = 1

    def add_from_embeddings(
        self, name: str, embeddings: List[np.ndarray], arid_no: str, user_id: Optional[int] = None
    ) -> EnrolledStudent:
        existing_arids = {s.arid_no for s in self.students.values()}
        if arid_no in existing_arids:
            logger.warning(
                "ARID %s is already assigned to another enrolled student — check for an "
                "ambiguous/duplicate name between student folders and roster.csv ('%s').",
                arid_no, name,
            )

        centroid = np.mean(embeddings, axis=0)
        centroid = centroid / (np.linalg.norm(centroid) + 1e-9)
        student = EnrolledStudent(
            identity_id=f"student_{self._next_index:04d}",
            name=name,
            arid_no=arid_no,
            angle_embeddings=[e.astype(np.float32) for e in embeddings],
            centroid=centroid.astype(np.float32),
            user_id=user_id,
        )
        self._next_index += 1
        self.students[student.identity_id] = student
        logger.info("Enrolled %-20s -> %s  (%d embedding[s] from database, incl. flips)", name, arid_no, len(embeddings))
        return student

    def match_by_cosine(self, embedding: np.ndarray) -> Tuple[Optional[EnrolledStudent], float]:
        """Fallback matcher used when there are fewer than 2 students (too few to train an SVM)."""
        if not self.students:
            return None, 0.0
        best_student, best_sim = None, -1.0
        for student in self.students.values():
            sim = float(np.dot(embedding, student.centroid))
            if sim > best_sim:
                best_student, best_sim = student, sim
        return best_student, best_sim


# ------------------------------------------------------------------ #
# Database helpers (NEW in Version 09)
# ------------------------------------------------------------------ #

def connect_to_database() -> pyodbc.Connection:
    """Opens the connection to the MEyePro database using your Windows login."""
    connection_string = (
        f"DRIVER={{{DB_DRIVER}}};"
        f"SERVER={DB_SERVER};"
        f"DATABASE={DB_NAME};"
        "Trusted_Connection=yes;"          # Windows login — no username/password needed
        "TrustServerCertificate=yes;"
    )
    try:
        conn = pyodbc.connect(connection_string)
    except pyodbc.Error as exc:
        raise ConnectionError(
            f"Could not connect to database '{DB_NAME}' on server '{DB_SERVER}'. "
            f"Check DB_SERVER / DB_NAME / DB_DRIVER in the CONFIG block and that SQL Server is running. "
            f"Details: {exc}"
        ) from exc
    logger.info("Connected to database '%s' on '%s'", DB_NAME, DB_SERVER)
    return conn


def embedding_to_bytes(embedding: np.ndarray) -> bytes:
    """512 float32 numbers -> 2048 raw bytes, ready for a VARBINARY column."""
    return np.asarray(embedding, dtype=np.float32).tobytes()


def bytes_to_embedding(data: bytes) -> np.ndarray:
    """2048 raw bytes from the database -> the same 512 float32 numbers again."""
    return np.frombuffer(data, dtype=np.float32).copy()


def find_student_user_id(conn: pyodbc.Connection, arid_no: str) -> Optional[int]:
    """Returns the UserID of the student with this ARID number, or None if there is no such student."""
    cursor = conn.cursor()
    cursor.execute("SELECT UserID FROM students WHERE AridNo = ?", arid_no)
    row = cursor.fetchone()
    return row.UserID if row else None


def register_placeholder_student(conn: pyodbc.Connection, name: str, arid_no: str) -> int:
    """Creates a PLACEHOLDER student so their photos can be saved (a photo row
    must point to an existing student — foreign key rule).

    Three rows are needed: users -> students, plus the section the student
    belongs to. The account is 'Inactive' and has no usable password, so nobody
    can sign in with it until the real details are filled in. Returns the new UserID."""
    cursor = conn.cursor()

    # 1. The placeholder section (created only the first time it is needed)
    cursor.execute("SELECT SectionID FROM sections WHERE SectionName = ?", PLACEHOLDER_SECTION_NAME)
    row = cursor.fetchone()
    if row:
        section_id = row.SectionID
    else:
        cursor.execute(
            "INSERT INTO sections (SectionName, Program, BatchYear) "
            "OUTPUT INSERTED.SectionID VALUES (?, ?, ?)",
            PLACEHOLDER_SECTION_NAME, PLACEHOLDER_TEXT, time.localtime().tm_year,
        )
        section_id = cursor.fetchone()[0]

    # 2. The users row — "Ali Raza" becomes FirstName "Ali", LastName "Raza"
    name_parts = name.split()
    first_name = name_parts[0]
    last_name = " ".join(name_parts[1:])
    placeholder_email = f"{arid_no.lower()}@not-set.local"      # Email must be unique, so it is built from the ARID
    cursor.execute(
        "INSERT INTO users (FirstName, LastName, Email, [Password], [Status]) "
        "OUTPUT INSERTED.UserID VALUES (?, ?, ?, ?, 'Inactive')",
        first_name, last_name, placeholder_email, "NOT-SET",
    )
    user_id = cursor.fetchone()[0]

    # 3. The students row (same UserID as the users row)
    cursor.execute(
        "INSERT INTO students (UserID, SectionID, AridNo, Discipline, [Session]) VALUES (?, ?, ?, ?, ?)",
        user_id, section_id, arid_no, PLACEHOLDER_TEXT, PLACEHOLDER_TEXT,
    )
    conn.commit()
    logger.warning(
        "'%s' (%s) was not in the students table — created a PLACEHOLDER account "
        "(UserID %d, Inactive, section '%s'). Fill in the real details later.",
        name, arid_no, user_id, PLACEHOLDER_SECTION_NAME,
    )
    return user_id


def get_saved_photos(conn: pyodbc.Connection, user_id: int) -> Dict[int, str]:
    """Returns {PhotoNo: PhotoPath} for the photos of this student that already
    have an embedding saved in the database."""
    cursor = conn.cursor()
    cursor.execute(
        "SELECT PhotoNo, PhotoPath FROM student_face_photos WHERE UserID = ? AND Embedding IS NOT NULL",
        user_id,
    )
    return {row.PhotoNo: row.PhotoPath for row in cursor.fetchall()}


def save_photo_embeddings(
    conn: pyodbc.Connection,
    user_id: int,
    photo_no: int,
    photo_path: str,
    embedding: np.ndarray,
    flipped_embedding: Optional[np.ndarray],
) -> None:
    """Saves one photo's embeddings in student_face_photos. If a row for this
    photo number already exists it is replaced."""
    flipped_bytes = embedding_to_bytes(flipped_embedding) if flipped_embedding is not None else None
    cursor = conn.cursor()
    cursor.execute("DELETE FROM student_face_photos WHERE UserID = ? AND PhotoNo = ?", user_id, photo_no)
    cursor.execute(
        "INSERT INTO student_face_photos (UserID, PhotoNo, PhotoPath, Embedding, FlippedEmbedding) "
        "VALUES (?, ?, ?, ?, ?)",
        user_id, photo_no, photo_path, embedding_to_bytes(embedding), flipped_bytes,
    )


# ------------------------------------------------------------------ #
# Step A — save the embeddings of NEW photos in the database
# ------------------------------------------------------------------ #

def _largest_face(faces):
    return max(faces, key=lambda f: (f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1]))


def compute_photo_embeddings(
    model: FaceAnalysis, image_path: Path
) -> Tuple[Optional[np.ndarray], Optional[np.ndarray]]:
    """Returns (embedding, flipped_embedding) for one photo.
    embedding is None if the photo could not be read or has no face in it."""
    img = cv2.imread(str(image_path))
    if img is None:
        logger.warning("Could not read %s — skipped.", image_path)
        return None, None

    faces = model.get(img)
    if not faces:
        logger.warning("%s: no face detected — skipped.", image_path.name)
        return None, None
    embedding = _largest_face(faces).normed_embedding

    # Horizontal-flip augmentation: a mirrored face is still a valid sample
    # of the same identity, and doubles the effective training data per
    # student without needing any new photos — helps the SVM generalize
    # with only a handful of source images per person.
    flipped_faces = model.get(cv2.flip(img, 1))
    flipped_embedding = _largest_face(flipped_faces).normed_embedding if flipped_faces else None
    return embedding, flipped_embedding


def save_new_embeddings_to_db(
    conn: pyodbc.Connection, model: FaceAnalysis, students_dir: str, roster_lookup: Dict[str, str]
) -> None:
    """Goes through STUDENTS_DIR and, for every photo whose embedding is NOT in
    the database yet, calculates it and saves it. Photos that are already saved
    are skipped, so on a normal "next run" this function calculates nothing."""
    root = Path(students_dir)
    if not root.exists():
        logger.info(
            "'%s' folder not found — nothing new to save, using only the embeddings already in the database.",
            students_dir,
        )
        return

    total_new, total_already_saved = 0, 0
    for folder in sorted(p for p in root.iterdir() if p.is_dir()):
        name = folder.name

        arid_no = roster_lookup.get(normalize_name(name))
        if arid_no is None:
            logger.warning(
                "'%s' has no matching name in roster.csv — student NOT enrolled "
                "(check for a typo between the folder name and the roster).", name
            )
            continue

        image_paths = sorted(p for p in folder.iterdir() if p.suffix.lower() in IMAGE_EXTS)
        if not image_paths:
            logger.warning("No photos found for '%s' — skipped.", name)
            continue
        if len(image_paths) > MAX_PHOTOS_PER_STUDENT:
            logger.warning(
                "'%s' has %d photos — only the first %d are used (the database allows %d per student).",
                name, len(image_paths), MAX_PHOTOS_PER_STUDENT, MAX_PHOTOS_PER_STUDENT,
            )
            image_paths = image_paths[:MAX_PHOTOS_PER_STUDENT]

        # Which student in the database do these photos belong to?
        user_id = find_student_user_id(conn, arid_no)
        if user_id is None:
            if not AUTO_REGISTER_MISSING_STUDENTS:
                logger.warning(
                    "'%s' (%s) is not in the students table — skipped. Add the student to the "
                    "database first, or set AUTO_REGISTER_MISSING_STUDENTS = True.", name, arid_no
                )
                continue
            user_id = register_placeholder_student(conn, name, arid_no)

        if REBUILD_EMBEDDINGS:
            conn.cursor().execute("DELETE FROM student_face_photos WHERE UserID = ?", user_id)

        saved_photos = get_saved_photos(conn, user_id)      # {PhotoNo: PhotoPath} already in the database
        new_count, already_saved_count = 0, 0
        for photo_no, path in enumerate(image_paths, start=1):
            photo_path = path.as_posix()                    # e.g. "students/Ali Raza/img1.jpg"

            if saved_photos.get(photo_no) == photo_path:    # this photo's embedding is already saved
                already_saved_count += 1
                continue

            embedding, flipped_embedding = compute_photo_embeddings(model, path)
            if embedding is None:
                continue
            save_photo_embeddings(conn, user_id, photo_no, photo_path, embedding, flipped_embedding)
            new_count += 1

        conn.commit()                                       # make this student's changes permanent
        total_new += new_count
        total_already_saved += already_saved_count
        logger.info(
            "%-20s -> %d photo(s) already in database, %d new embedding(s) saved",
            name, already_saved_count, new_count,
        )

    logger.info(
        "Database sync complete: %d photo(s) were already saved, %d new photo(s) calculated and saved",
        total_already_saved, total_new,
    )


# ------------------------------------------------------------------ #
# Step B — load every saved embedding FROM the database and enroll
# ------------------------------------------------------------------ #

def load_embeddings_from_db(
    conn: pyodbc.Connection, store: FaceMemoryStore, roster_lookup: Dict[str, str]
) -> None:
    """Reads the saved embeddings from student_face_photos and enrolls every
    student who is on the roster. No photo is opened and nothing is
    recalculated here — this is all the enrollment a "next run" needs."""
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT s.UserID, s.AridNo, u.FirstName, u.LastName, p.Embedding, p.FlippedEmbedding
        FROM student_face_photos AS p
        JOIN students AS s ON s.UserID = p.UserID
        JOIN users    AS u ON u.UserID = s.UserID
        WHERE p.Embedding IS NOT NULL
        ORDER BY s.UserID, p.PhotoNo
        """
    )

    roster_arids = set(roster_lookup.values())
    students_found: Dict[int, dict] = {}        # UserID -> {"name", "arid_no", "embeddings"}
    for row in cursor.fetchall():
        if row.AridNo not in roster_arids:      # in the database, but not on this roster
            continue
        student = students_found.setdefault(
            row.UserID,
            {"name": f"{row.FirstName} {row.LastName}".strip(), "arid_no": row.AridNo, "embeddings": []},
        )
        student["embeddings"].append(bytes_to_embedding(row.Embedding))
        if row.FlippedEmbedding is not None:
            student["embeddings"].append(bytes_to_embedding(row.FlippedEmbedding))

    for user_id, student in students_found.items():
        store.add_from_embeddings(student["name"], student["embeddings"], student["arid_no"], user_id)

    if not store.students:
        raise RuntimeError(
            "No embeddings were found in the database for the students on roster.csv — check that "
            f"'{STUDENTS_DIR}' has one photo folder per student and that the folder names match the "
            "'name' column in roster.csv."
        )
    logger.info(
        "Loaded %d embedding(s) for %d student(s) from the database",
        sum(len(s.angle_embeddings) for s in store.students.values()), len(store.students),
    )


# ------------------------------------------------------------------ #
# Trained classifier (this is the "model training" step)
# ------------------------------------------------------------------ #

class FaceClassifier:
    """The SVM decides WHICH enrolled student an embedding belongs to (a hard
    prediction). Confidence is then computed separately as cosine similarity to
    that student's own centroid — see module docstring, point (a), for why this
    is more reliable than using the SVM's predict_proba()."""

    def __init__(self):
        self.svm: Optional[SVC] = None

    def train(self, store: FaceMemoryStore) -> None:
        X, y = [], []
        for identity_id, student in store.students.items():
            for emb in student.angle_embeddings:
                X.append(emb)
                y.append(identity_id)

        if len(store.students) < 2:
            self.svm = None
            logger.warning(
                "Only %d student enrolled — need at least 2 to train an SVM. "
                "Using cosine-similarity matching instead.", len(store.students)
            )
            return

        self.svm = SVC(kernel=SVM_KERNEL, C=1.0)  # no probability=True — see docstring point (a)
        self.svm.fit(np.array(X), y)
        logger.info("Trained SVM on %d embeddings (incl. flips) across %d students", len(X), len(store.students))

    def predict(self, embedding: np.ndarray, store: FaceMemoryStore) -> Tuple[Optional[EnrolledStudent], float]:
        """Returns (matched_student_or_None, confidence), where confidence is
        cosine similarity to the predicted student's centroid, gated by
        COSINE_THRESHOLD."""
        if self.svm is not None:
            identity_id = self.svm.predict([embedding])[0]
            student = store.students[identity_id]
            confidence = float(np.dot(embedding, student.centroid))
        else:
            student, confidence = store.match_by_cosine(embedding)
            if student is None:
                return None, confidence

        if confidence >= COSINE_THRESHOLD:
            return student, confidence
        return None, confidence


# ------------------------------------------------------------------ #
# Region-of-interest + face-quality filtering (front rows only)
# ------------------------------------------------------------------ #

def _face_center_in_roi(bbox, frame_w: int, frame_h: int) -> bool:
    x1, y1, x2, y2 = bbox
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    return (
        ROI_X_MIN_RATIO * frame_w <= cx <= ROI_X_MAX_RATIO * frame_w
        and ROI_Y_MIN_RATIO * frame_h <= cy <= ROI_Y_MAX_RATIO * frame_h
    )


def _face_is_sharp_enough(frame, bbox, min_variance: float = MIN_BLUR_VARIANCE) -> bool:
    x1, y1, x2, y2 = map(int, bbox)
    x1, y1 = max(0, x1), max(0, y1)
    crop = frame[y1:y2, x1:x2]
    if crop.size == 0:
        return False
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    return cv2.Laplacian(gray, cv2.CV_64F).var() >= min_variance


def _draw_roi_boundary(frame) -> None:
    h, w = frame.shape[:2]
    x1, y1 = int(ROI_X_MIN_RATIO * w), int(ROI_Y_MIN_RATIO * h)
    x2, y2 = int(ROI_X_MAX_RATIO * w) - 1, int(ROI_Y_MAX_RATIO * h) - 1
    cv2.rectangle(frame, (x1, y1), (x2, y2), (255, 200, 0), 2)
    cv2.putText(frame, "RECOGNITION ZONE (front rows)", (x1 + 6, y1 + 22),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 200, 0), 2, cv2.LINE_AA)


# ------------------------------------------------------------------ #
# Frame annotation helpers
# ------------------------------------------------------------------ #

COLOR_KNOWN = (79, 158, 46)      # BGR — green, an enrolled student
COLOR_UNKNOWN = (60, 60, 200)    # BGR — red, unmatched face (inside ROI, sharp, but no confident match)
COLOR_SKIPPED = (140, 140, 140)  # BGR — gray, too blurry to judge reliably
PANEL_BG = (24, 24, 24)


def _draw_face_label(frame, bbox, text: str, color, subtext: Optional[str] = None) -> None:
    x1, y1, x2, y2 = map(int, bbox)
    cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)
    lines = [text] + ([subtext] if subtext else [])
    sizes = [cv2.getTextSize(t, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 2)[0] for t in lines]
    line_h = sizes[0][1] + 10
    box_w = max(w for w, _ in sizes) + 10
    top = max(0, y1 - line_h * len(lines) - 2)
    cv2.rectangle(frame, (x1, top), (x1 + box_w, top + line_h * len(lines) + 2), color, -1)
    for i, t in enumerate(lines):
        ty = top + line_h * (i + 1) - 4
        cv2.putText(frame, t, (x1 + 5, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 2)


def _draw_details_panel(frame, current_matches) -> None:
    """Lists every student recognized in THIS frame, top-left corner.
    Each entry is (student, confidence)."""
    x0, y0 = 12, 12
    line_h = 22
    rows = max(1, len(current_matches))
    panel_w, panel_h = 640, 34 + rows * line_h

    overlay = frame.copy()
    cv2.rectangle(overlay, (x0, y0), (x0 + panel_w, y0 + panel_h), PANEL_BG, -1)
    frame[:] = cv2.addWeighted(overlay, 0.65, frame, 0.35, 0)

    cv2.putText(frame, "DETECTED STUDENTS", (x0 + 10, y0 + 22),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)

    if not current_matches:
        cv2.putText(frame, "- none in frame -", (x0 + 10, y0 + 44),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (160, 160, 160), 1, cv2.LINE_AA)
        return

    for i, (student, confidence) in enumerate(current_matches):
        y = y0 + 44 + i * line_h
        text = f"{student.name}  |  {student.arid_no}  |  {confidence*100:.0f}%"
        cv2.putText(frame, text, (x0 + 10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (150, 255, 150), 1, cv2.LINE_AA)


# ------------------------------------------------------------------ #
# Frame extraction — samples the video instead of processing every frame
# ------------------------------------------------------------------ #

def extract_frames_from_video(
    video_path: str, frames_dir: str, interval_seconds: float = FRAME_INTERVAL_SECONDS
) -> List[Path]:
    """Saves one frame every `interval_seconds` of video time into frames_dir."""
    out_dir = Path(frames_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise FileNotFoundError(f"Could not open video: {video_path}")

    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    frame_step = max(1, int(round(fps * interval_seconds)))

    saved_paths: List[Path] = []
    frame_idx = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if frame_idx % frame_step == 0:
            timestamp_sec = frame_idx / fps
            out_path = out_dir / f"frame_{int(timestamp_sec):06d}s.jpg"
            cv2.imwrite(str(out_path), frame)
            saved_paths.append(out_path)
        frame_idx += 1

    cap.release()
    logger.info(
        "Extracted %d frame(s) from %s every %.0fs -> '%s/'",
        len(saved_paths), video_path, interval_seconds, frames_dir,
    )
    return saved_paths


# ------------------------------------------------------------------ #
# Recognition on the sampled frames (this is what attendance is based on)
# ------------------------------------------------------------------ #

def process_frames_folder(
    store: FaceMemoryStore,
    classifier: FaceClassifier,
    model: FaceAnalysis,
    frames_dir: str,
    annotated_dir: str = ANNOTATED_FRAMES_DIR,
    detections_out: Optional[List[dict]] = None,
) -> Dict[str, int]:
    """Runs recognition on every image already saved in frames_dir, restricted
    to faces inside the configured ROI (front rows) and sharp enough to judge,
    writes an annotated copy of each into annotated_dir, and returns
    {arid_no: number of sampled frames the student was recognized in}
    (NEW in Version 10 - Version 09 returned only the set of ARIDs).

    If detections_out is given (an empty list), the same event that goes to
    RECOGNITION_LOG_PATH for every recognized face is also appended to it -
    the video tracking server uses that to save the detections in the
    database."""
    frame_paths = sorted(Path(frames_dir).glob("*.jpg")) + sorted(Path(frames_dir).glob("*.png"))
    if not frame_paths:
        raise FileNotFoundError(f"No frame images found in '{frames_dir}' - run extract_frames_from_video first.")

    Path(annotated_dir).mkdir(parents=True, exist_ok=True)
    session_id = f"session_{int(time.time())}"
    frames_with_student: Dict[str, Set[str]] = {}    # arid_no -> the frame files the student was seen in

    with open(RECOGNITION_LOG_PATH, "a") as log_file:
        for path in frame_paths:
            frame = cv2.imread(str(path))
            if frame is None:
                logger.warning("Could not read %s - skipped.", path)
                continue

            frame_h, frame_w = frame.shape[:2]
            all_faces = model.get(frame)
            faces_in_roi = [f for f in all_faces if _face_center_in_roi(f.bbox, frame_w, frame_h)]

            current_matches = []
            for face in faces_in_roi:
                if not _face_is_sharp_enough(frame, face.bbox):
                    _draw_face_label(frame, face.bbox, "Low quality (skipped)", COLOR_SKIPPED)
                    continue

                student, confidence = classifier.predict(face.normed_embedding, store)
                if student is not None:
                    label = f"{student.name}  {student.arid_no}  {confidence*100:.0f}%"
                    _draw_face_label(frame, face.bbox, label, COLOR_KNOWN)
                    current_matches.append((student, confidence))
                    frames_with_student.setdefault(student.arid_no, set()).add(path.name)

                    x1, y1, x2, y2 = (int(v) for v in face.bbox)
                    event = {
                        "session_id": session_id,
                        "frame": path.name,
                        "identity_id": student.identity_id,
                        "identity_name": student.name,
                        "arid_no": student.arid_no,
                        "role": "student",
                        "match_confidence": round(confidence, 4),
                        "bbox": [x1, y1, x2, y2],          # face box in the frame: left, top, right, bottom
                        "resolved_ts": round(time.time(), 3),
                    }
                    log_file.write(json.dumps(event) + "\n")
                    log_file.flush()
                    if detections_out is not None:
                        detections_out.append(event)
                else:
                    label = f"Unknown  ({confidence*100:.0f}%)"
                    _draw_face_label(frame, face.bbox, label, COLOR_UNKNOWN)

            _draw_roi_boundary(frame)
            _draw_details_panel(frame, current_matches)
            cv2.imwrite(str(Path(annotated_dir) / path.name), frame)
            logger.info("%s -> %d face(s) in ROI, %d recognized", path.name, len(faces_in_roi), len(current_matches))

    frames_seen = {arid: len(frames) for arid, frames in frames_with_student.items()}
    logger.info(
        "Frame-based recognition complete: %d unique student(s) recognized across %d frame(s)",
        len(frames_seen), len(frame_paths),
    )
    return frames_seen


# ------------------------------------------------------------------ #
# Attendance marking — reuses the roster rows already loaded up front
# ------------------------------------------------------------------ #

def mark_attendance(
    roster_rows: List[dict],
    frames_seen: Dict[str, int],
    output_csv_path: str,
) -> None:
    """Marks each already-loaded roster row Present if its ARID was recognized
    in at least MIN_PRESENT_FRAMES sampled frames (they need not be
    consecutive), Absent otherwise, and writes output_csv_path with two extra
    columns: status and frames_seen.
    frames_seen is what process_frames_folder() returned: {arid_no: count}."""
    if not roster_rows:
        raise ValueError("Roster is empty - nothing to mark attendance for.")

    arid_col = next(fn for fn in roster_rows[0].keys() if fn.strip().lower() == "arid_no")
    out_fieldnames = list(roster_rows[0].keys())
    for col in ("status", "frames_seen"):
        if col not in out_fieldnames:
            out_fieldnames.append(col)

    present_count = 0
    for row in roster_rows:
        arid = (row.get(arid_col) or "").strip()
        count = frames_seen.get(arid, 0)
        is_present = count >= MIN_PRESENT_FRAMES
        row["status"] = "Present" if is_present else "Absent"
        row["frames_seen"] = count
        present_count += int(is_present)

    with open(output_csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=out_fieldnames)
        writer.writeheader()
        writer.writerows(roster_rows)

    logger.info(
        "Attendance: %d present / %d total on roster (rule: seen in at least %d frames) -> %s",
        present_count, len(roster_rows), MIN_PRESENT_FRAMES, output_csv_path,
    )


# ------------------------------------------------------------------ #
# Run
# ------------------------------------------------------------------ #

if __name__ == "__main__":
    conn = connect_to_database()            # first, so a database problem shows up straight away
    model = build_face_model(use_gpu=True)

    roster_rows, roster_lookup = load_roster(ROSTER_CSV_PATH)

    # --- NEW in Version 09: the embeddings live in the database ---
    # Step A: photos that are not in the database yet -> calculate + save (does nothing on a "next run")
    save_new_embeddings_to_db(conn, model, STUDENTS_DIR, roster_lookup)
    # Step B: enroll the students from the embeddings saved in the database (every run)
    store = FaceMemoryStore()
    load_embeddings_from_db(conn, store, roster_lookup)
    conn.close()

    classifier = FaceClassifier()
    classifier.train(store)

    extract_frames_from_video(VIDEO_PATH, FRAMES_DIR, FRAME_INTERVAL_SECONDS)

    frames_seen = process_frames_folder(store, classifier, model, FRAMES_DIR)

    mark_attendance(roster_rows, frames_seen, ATTENDANCE_REPORT_PATH)

    # ==================================================================
    # OPTIONAL — FULL ANNOTATED VIDEO OUTPUT
    # ==================================================================
    # Slower: processes every single frame of the original video instead
    # of the sampled frames above. Not needed for attendance (that's
    # already done above) — this is only for a complete annotated video
    # to watch afterward. Same ROI + blur filtering applies.
    #
    # To use it: uncomment BOTH the function definition below AND the
    # call to it here.
    #
    # OUTPUT_VIDEO_PATH = "annotated_output.mp4"
    # process_video_to_file(store, classifier, model, VIDEO_PATH, OUTPUT_VIDEO_PATH)


# ======================================================================
# OPTIONAL — FULL ANNOTATED VIDEO OUTPUT (uncomment everything below to
# enable). Also uncomment the matching call in the __main__ block above.
# ======================================================================
#
# def _iou(box_a, box_b) -> float:
#     xa1, ya1, xa2, ya2 = box_a
#     xb1, yb1, xb2, yb2 = box_b
#     ix1, iy1 = max(xa1, xb1), max(ya1, yb1)
#     ix2, iy2 = min(xa2, xb2), min(ya2, yb2)
#     iw, ih = max(0, ix2 - ix1), max(0, iy2 - iy1)
#     inter = iw * ih
#     area_a = max(0, xa2 - xa1) * max(0, ya2 - ya1)
#     area_b = max(0, xb2 - xb1) * max(0, yb2 - yb1)
#     union = area_a + area_b - inter
#     return inter / union if union > 0 else 0.0
#
#
# class SimpleIOUTracker:
#     """Assigns a stable id to each face across consecutive frames, so the
#     same face isn't logged twice on every frame it appears in."""
#     def __init__(self, iou_threshold: float = 0.3, max_age: int = 15):
#         self.iou_threshold = iou_threshold
#         self.max_age = max_age
#         self._tracks: Dict[int, Dict] = {}
#         self._next_id = 1
#
#     def update(self, boxes: List[Tuple[float, float, float, float]]) -> List[int]:
#         assigned = [None] * len(boxes)
#         candidates = []
#         for i, box in enumerate(boxes):
#             for tid, info in self._tracks.items():
#                 score = _iou(box, info["bbox"])
#                 if score >= self.iou_threshold:
#                     candidates.append((score, i, tid))
#         candidates.sort(key=lambda c: c[0], reverse=True)
#
#         used = set()
#         for score, i, tid in candidates:
#             if assigned[i] is None and tid not in used:
#                 assigned[i] = tid
#                 used.add(tid)
#         for i in range(len(boxes)):
#             if assigned[i] is None:
#                 assigned[i] = self._next_id
#                 self._next_id += 1
#
#         seen = set(assigned)
#         for tid in list(self._tracks.keys()):
#             if tid not in seen:
#                 self._tracks[tid]["age"] += 1
#                 if self._tracks[tid]["age"] > self.max_age:
#                     del self._tracks[tid]
#         for i, box in enumerate(boxes):
#             self._tracks[assigned[i]] = {"bbox": box, "age": 0}
#         return assigned
#
#
# def process_video_to_file(
#     store: FaceMemoryStore,
#     classifier: FaceClassifier,
#     model: FaceAnalysis,
#     video_path: str,
#     output_path: str,
# ) -> Set[str]:
#     """Runs the whole video through detection + recognition (ROI + blur
#     filtering applied, same as process_frames_folder), writes a fully
#     annotated copy to output_path, and returns the set of ARID numbers
#     recognized anywhere in it."""
#     cap = cv2.VideoCapture(video_path)
#     if not cap.isOpened():
#         raise FileNotFoundError(f"Could not open video: {video_path}")
#
#     fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
#     width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
#     height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
#     total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
#
#     fourcc = cv2.VideoWriter_fourcc(*"mp4v")
#     writer = cv2.VideoWriter(output_path, fourcc, fps, (width, height))
#     if not writer.isOpened():
#         cap.release()
#         raise RuntimeError(f"Could not open video writer for: {output_path}")
#
#     session_id = f"session_{int(time.time())}"
#     tracker = SimpleIOUTracker()
#     seen_tracks: set = set()
#     recognized_arids: Set[str] = set()
#     frame_idx = 0
#
#     logger.info("Processing %s (%d frames @ %.1f fps)...", video_path, total_frames, fps)
#
#     with open(RECOGNITION_LOG_PATH, "a") as log_file:
#         while True:
#             ok, frame = cap.read()
#             if not ok:
#                 break
#
#             frame_h, frame_w = frame.shape[:2]
#             all_faces = model.get(frame)
#             faces_in_roi = [f for f in all_faces if _face_center_in_roi(f.bbox, frame_w, frame_h)]
#             boxes = [tuple(f.bbox.tolist()) for f in faces_in_roi]
#             track_ids = tracker.update(boxes)
#
#             current_matches = []
#             for face, track_id in zip(faces_in_roi, track_ids):
#                 if not _face_is_sharp_enough(frame, face.bbox):
#                     _draw_face_label(frame, face.bbox, "Low quality (skipped)", COLOR_SKIPPED)
#                     continue
#
#                 student, confidence = classifier.predict(face.normed_embedding, store)
#                 if student is not None:
#                     label = f"{student.name}  {student.arid_no}  {confidence*100:.0f}%"
#                     _draw_face_label(frame, face.bbox, label, COLOR_KNOWN)
#                     current_matches.append((student, confidence))
#                     recognized_arids.add(student.arid_no)
#
#                     if track_id not in seen_tracks:
#                         seen_tracks.add(track_id)
#                         event = {
#                             "session_id": session_id,
#                             "track_id": track_id,
#                             "identity_id": student.identity_id,
#                             "identity_name": student.name,
#                             "arid_no": student.arid_no,
#                             "role": "student",
#                             "match_confidence": round(confidence, 4),
#                             "resolved_ts": round(time.time(), 3),
#                         }
#                         log_file.write(json.dumps(event) + "\n")
#                         log_file.flush()
#                 else:
#                     _draw_face_label(frame, face.bbox, f"Unknown ({confidence*100:.0f}%)", COLOR_UNKNOWN)
#
#             _draw_roi_boundary(frame)
#             _draw_details_panel(frame, current_matches)
#             writer.write(frame)
#
#             frame_idx += 1
#             if total_frames and frame_idx % 100 == 0:
#                 logger.info("  ...%d/%d frames (%.0f%%)", frame_idx, total_frames, 100 * frame_idx / total_frames)
#
#     cap.release()
#     writer.release()
#     logger.info("Annotated video written to %s (%d frames, %d student(s) recognized)",
#                 output_path, frame_idx, len(recognized_arids))
#     return recognized_arids
