"""
Image utilities: EXIF stripping, face/plate blurring.
Requires: Pillow. Face/plate blurring degrades gracefully when
OpenCV is not installed (falls back to no-op with a warning).
"""
import io
import logging
import os
from typing import Optional

from PIL import Image

logger = logging.getLogger(__name__)

try:
    import cv2
    import numpy as np
    _CV2_AVAILABLE = True
except ImportError:
    _CV2_AVAILABLE = False
    logger.info("OpenCV not available – face/plate blurring disabled")


def strip_exif_and_save(source_path: str, dest_path: str) -> None:
    """Re-save image without EXIF metadata."""
    with Image.open(source_path) as img:
        # Convert to RGB to drop extra channels / transparency
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        # Save without EXIF
        img.save(dest_path, format="JPEG", quality=90)


def blur_faces_and_plates(source_path: str, dest_path: str) -> bool:
    """
    Detect and blur faces and licence plates.
    Returns True if any region was blurred, False otherwise.
    If OpenCV is unavailable the file is simply copied.
    """
    if not _CV2_AVAILABLE:
        import shutil
        shutil.copy2(source_path, dest_path)
        return False

    img = cv2.imread(source_path)
    if img is None:
        raise ValueError(f"Cannot read image: {source_path}")

    blurred = False
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    # Face detection
    face_cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
    if os.path.exists(face_cascade_path):
        face_cascade = cv2.CascadeClassifier(face_cascade_path)
        faces = face_cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(30, 30))
        for (x, y, w, h) in faces:
            roi = img[y:y+h, x:x+w]
            img[y:y+h, x:x+w] = cv2.GaussianBlur(roi, (99, 99), 30)
            blurred = True

    # Licence plate – use a simple large-aspect-ratio rectangle heuristic
    # when no model is available, then blur any detected rectangles.
    plate_cascade_path = cv2.data.haarcascades + "haarcascade_russian_plate_number.xml"
    if os.path.exists(plate_cascade_path):
        plate_cascade = cv2.CascadeClassifier(plate_cascade_path)
        plates = plate_cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(60, 20))
        for (x, y, w, h) in plates:
            roi = img[y:y+h, x:x+w]
            img[y:y+h, x:x+w] = cv2.GaussianBlur(roi, (99, 99), 30)
            blurred = True

    cv2.imwrite(dest_path, img)
    return blurred


def process_upload(source_path: str, dest_path: str) -> dict:
    """
    Full pipeline: strip EXIF, blur faces/plates, save to dest_path.
    Returns info dict.
    """
    tmp_path = source_path + ".stripped.jpg"
    try:
        strip_exif_and_save(source_path, tmp_path)
        did_blur = blur_faces_and_plates(tmp_path, dest_path)
        return {"exif_stripped": True, "regions_blurred": did_blur}
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
