"""Local image preparation and Tesseract OCR with original-image coordinates."""

import csv
import math

import subprocess
import time
from dataclasses import dataclass
from functools import lru_cache
from io import StringIO
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from typing import Protocol

import cv2
import numpy as np
from PIL import Image, ImageOps
from app.core.images import IMAGE_TYPES

MAX_EDGE = 3200
MAX_WORDS = 3000
cv2.setNumThreads(1)


class OCRProvider(Protocol):
    def recognize(self, page: dict, storage) -> dict: ...


@dataclass
class PreparedImage:
    image: Image.Image
    original_to_processed: list[list[float]]
    deskew_degrees: float


def orient(image, operation):
    w, h = image.size
    transforms = {
        2: (Image.Transpose.FLIP_LEFT_RIGHT, [[-1, 0, w], [0, 1, 0]]),
        3: (Image.Transpose.ROTATE_180, [[-1, 0, w], [0, -1, h]]),
        4: (Image.Transpose.FLIP_TOP_BOTTOM, [[1, 0, 0], [0, -1, h]]),
        5: (Image.Transpose.TRANSPOSE, [[0, 1, 0], [1, 0, 0]]),
        6: (Image.Transpose.ROTATE_270, [[0, -1, h], [1, 0, 0]]),
        7: (Image.Transpose.TRANSVERSE, [[0, -1, h], [-1, 0, w]]),
        8: (Image.Transpose.ROTATE_90, [[0, 1, 0], [-1, 0, w]]),
    }
    if operation not in transforms:
        return image, np.eye(3)
    transpose, rows = transforms[operation]
    return image.transpose(transpose), np.array([*rows, [0, 0, 1]], dtype=float)


def deskew(gray):
    edges = cv2.Canny(gray, 60, 160)
    width = gray.shape[1]
    segments = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=55,
                              minLineLength=max(50, width // 5), maxLineGap=18)
    angles = []
    if segments is not None:
        for x0, y0, x1, y1 in segments[:, 0]:
            angle = math.degrees(math.atan2(float(y1 - y0), float(x1 - x0)))
            angle = (angle + 90) % 180 - 90
            if abs(angle) <= 10:
                angles.append(angle)
    angle = median(angles) if len(angles) >= 3 else 0
    if abs(angle) < 0.25:
        return gray, np.eye(3), 0
    height, width = gray.shape
    rotation = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1)
    # Expand the image to retain source content near the corners.
    corners = np.array([[0, 0, 1], [width, 0, 1], [0, height, 1], [width, height, 1]]) @ rotation.T
    low, high = np.floor(corners.min(0)), np.ceil(corners.max(0))
    rotation[:, 2] -= low
    size = tuple(int(value) for value in high - low)
    result = cv2.warpAffine(gray, rotation, size, borderValue=255)
    return result, np.vstack([rotation, [0, 0, 1]]), float(angle)


def prepare_image(storage, page, *, max_edge=MAX_EDGE, improve=True):
    with storage.open_original(page["storage_key"]) as file, Image.open(file, formats=tuple(IMAGE_TYPES)) as source:
        w, h = source.size
        if w * h > 20_000_000:
            raise ValueError("image exceeds pixel limit")
        crop = page.get("crop_bbox") or [0, 0, w, h]
        x0, y0, x1, y1 = crop
        if not 0 <= x0 < x1 <= w or not 0 <= y0 < y1 <= h:
            raise ValueError("crop outside image")
        exif = source.getexif().get(274, 1)
        image = source.crop(crop).convert("L" if improve else "RGB")
    matrix = np.array([[1, 0, -x0], [0, 1, -y0], [0, 0, 1]], dtype=float)
    image, exif_matrix = orient(image, exif)
    image, manual_matrix = orient(image, {90: 6, 180: 3, 270: 8}.get(page.get("rotation", 0)))
    matrix = manual_matrix @ exif_matrix @ matrix
    before_w, before_h = image.size
    image.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
    matrix = np.diag([image.width / before_w, image.height / before_h, 1]) @ matrix
    angle = 0
    if improve:
        gray, adjustment, angle = deskew(np.asarray(ImageOps.autocontrast(image)))
        image = Image.fromarray(gray)
        matrix = adjustment @ matrix
        w, h = image.size
        image.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
        matrix = np.diag([image.width / w, image.height / h, 1]) @ matrix
    return PreparedImage(image, matrix.tolist(), angle)


def project_box(inverse, left, top, right, bottom, bounds):
    points = np.array([[left, top, 1], [right, top, 1], [left, bottom, 1], [right, bottom, 1]]) @ inverse.T
    x0, y0, x1, y1 = bounds
    return [max(x0, math.floor(points[:, 0].min())), max(y0, math.floor(points[:, 1].min())),
            min(x1, math.ceil(points[:, 0].max())), min(y1, math.ceil(points[:, 1].max()))]


def reconstruct(tsv, page, transform):
    inverse = np.linalg.inv(transform)
    bounds = page.get("crop_bbox") or [0, 0, page["width"], page["height"]]
    words = []
    for row in csv.DictReader(StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        content = (row.get("text") or "").strip()
        if row.get("level") != "5" or not content:
            continue
        x, y, w, h = (int(row[key]) for key in ("left", "top", "width", "height"))
        words.append({"text": content[:200], "confidence": float(row["conf"]), "x": x, "y": y, "w": w, "h": h,
                      "bbox": project_box(inverse, x, y, x + w, y + h, bounds),
                      "source_line": [int(row[key]) for key in ("block_num", "par_num", "line_num")]})
        if len(words) == MAX_WORDS:
            break
    # Group vertically overlapping words independently of Tesseract column boundaries.
    rows = []
    for word in sorted(words, key=lambda word: (word["y"] + word["h"] / 2, word["x"])):
        center = word["y"] + word["h"] / 2
        if not rows or abs(center - rows[-1][0]) > max(4, min(word["h"], rows[-1][1]) * .55):
            rows.append((center, word["h"], []))
        rows[-1][2].append(word)
    layout = []
    for index, (_, _, parts) in enumerate(rows, 1):
        parts.sort(key=lambda word: word["x"])
        cells = []
        for n, part in enumerate(parts):
            previous = parts[n - 1] if n else None
            if previous and part["x"] - previous["x"] - previous["w"] < max(18, part["h"] * 1.2):
                cells[-1] += " " + part["text"]
            else:
                cells.append(part["text"])
        boxes = [part["bbox"] for part in parts]
        layout.append({
            "id": f'p{page["page_number"]}-r{index}', "cells": cells, "words": parts,
            "bbox": [min(box[0] for box in boxes), min(box[1] for box in boxes),
                     max(box[2] for box in boxes), max(box[3] for box in boxes)],
        })
    return layout


@lru_cache(maxsize=1)
def tesseract_version():
    return subprocess.run(["tesseract", "--version"], check=True, capture_output=True,
                          text=True, timeout=5).stdout.splitlines()[0][:100]


class TesseractProvider:
    def recognize(self, page, storage):
        started = time.monotonic()
        prepared = prepare_image(storage, page)
        with TemporaryDirectory(dir=storage.root / "temporary") as temporary:
            path = Path(temporary) / "page.png"
            prepared.image.save(path)
            result = subprocess.run(
                ["tesseract", str(path), "stdout", "-l", "vie+eng", "--psm", "6", "tsv"],
                check=True, capture_output=True, text=True, timeout=30,
            )
        layout = reconstruct(result.stdout, page, prepared.original_to_processed)
        words = [word for row in layout for word in row["words"]]
        return {
            "invoice_page_id": page["id"], "asset_id": page["asset_id"], "page_number": page["page_number"],
            "engine": "tesseract", "engine_version": tesseract_version(),
            "configuration": {"languages": "vie+eng", "psm": 6, "deskew_degrees": prepared.deskew_degrees,
                              "original_to_processed": prepared.original_to_processed, "crop_bbox": page.get("crop_bbox"),
                              "rotation": page.get("rotation", 0)},
            "raw_text": "\n".join(" | ".join(row["cells"]) for row in layout),
            "structured_output": {"rows": layout, "word_count": len(words),
                                  "mean_confidence": round(sum(word["confidence"] for word in words) / len(words), 2) if words else 0},
            "processing_time_ms": int((time.monotonic() - started) * 1000),
        }
