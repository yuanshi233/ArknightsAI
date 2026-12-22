from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image


@dataclass(frozen=True)
class OcrModelPaths:
    detection: Path
    recognition: Path
    keys: Path


@dataclass(frozen=True)
class OnnxText:
    text: str
    confidence: float
    left: float
    top: float
    right: float
    bottom: float


_SESSIONS: dict[tuple[str, float, str], Any] = {}
_KEYS: dict[tuple[str, float], list[str]] = {}
_MODELS: dict[tuple[str, str], OcrModelPaths | None] = {}


def _session(path: Path):
    import onnxruntime as ort

    key = (str(path.resolve()), path.stat().st_mtime, "cpu")
    cached = _SESSIONS.get(key)
    if cached is not None:
        return cached
    options = ort.SessionOptions()
    options.intra_op_num_threads = 3
    options.inter_op_num_threads = 1
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    session = ort.InferenceSession(
        str(path),
        sess_options=options,
        providers=["CPUExecutionProvider"],
    )
    _SESSIONS[key] = session
    return session


def _load_keys(path: Path) -> list[str]:
    key = (str(path.resolve()), path.stat().st_mtime)
    cached = _KEYS.get(key)
    if cached is not None:
        return cached
    text = path.read_text(encoding="utf-8")
    keys = text.split("\n")
    if keys and keys[-1] == "":
        keys.pop()
    _KEYS[key] = keys
    return keys


def _valid_model_dir(path: Path) -> OcrModelPaths | None:
    detection = path / "det" / "inference.onnx"
    recognition = path / "rec" / "inference.onnx"
    keys = path / "rec" / "keys.txt"
    if detection.is_file() and recognition.is_file() and keys.is_file():
        return OcrModelPaths(detection=detection, recognition=recognition, keys=keys)
    return None


def find_ocr_models(model_root: Path | None, *, prefer_ascii: bool = False) -> OcrModelPaths | None:
    if model_root is None:
        return None
    root = Path(model_root)
    cache_key = (str(root.resolve()), "ascii" if prefer_ascii else "cjk")
    if cache_key in _MODELS:
        return _MODELS[cache_key]

    preferred = ("PaddleCharOCR", "PaddleOCR") if prefer_ascii else ("PaddleOCR", "PaddleCharOCR")
    direct_bases = [
        root,
        root / "common" / "ocr",
        root / "ocr",
        root / "packs",
    ]
    for base in direct_bases:
        for name in preferred:
            model = _valid_model_dir(base / name)
            if model is not None:
                _MODELS[cache_key] = model
                return model

    if root.is_dir():
        matches: list[Path] = []
        for name in preferred:
            matches.extend(root.glob(f"**/{name}/det/inference.onnx"))
        ordered = sorted(
            {path.parent.parent for path in matches},
            key=lambda path: (len(path.parts), str(path).casefold()),
        )
        for directory in ordered:
            model = _valid_model_dir(directory)
            if model is not None:
                _MODELS[cache_key] = model
                return model
    return None


def _normalize_detection(image: np.ndarray) -> np.ndarray:
    mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
    std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
    array = image.astype(np.float32) / 255.0
    array = (array - mean) / std
    return np.ascontiguousarray(array.transpose(2, 0, 1)[None, ...])


def _normalize_recognition(image: np.ndarray) -> np.ndarray:
    array = image.astype(np.float32) / 255.0
    array = (array - 0.5) / 0.5
    return np.ascontiguousarray(array.transpose(2, 0, 1)[None, ...])


def _detect_boxes(rgb: np.ndarray, detection_path: Path) -> list[tuple[int, int, int, int, float]]:
    height, width = rgb.shape[:2]
    scale = min(1.0, 960.0 / max(height, width))
    resized_height = max(32, int(round(height * scale / 32)) * 32)
    resized_width = max(32, int(round(width * scale / 32)) * 32)
    resized = cv2.resize(rgb, (resized_width, resized_height), interpolation=cv2.INTER_LINEAR)
    if resized_height % 32 or resized_width % 32:
        pad_h = (32 - resized_height % 32) % 32
        pad_w = (32 - resized_width % 32) % 32
        resized = cv2.copyMakeBorder(
            resized, 0, pad_h, 0, pad_w, cv2.BORDER_CONSTANT, value=(0, 0, 0)
        )
    input_tensor = _normalize_detection(resized)
    session = _session(detection_path)
    input_name = session.get_inputs()[0].name
    output = session.run(None, {input_name: input_tensor})[0]
    probability = np.asarray(output)
    if probability.ndim == 4:
        probability = probability[0, 0]
    elif probability.ndim == 3:
        probability = probability[0]
    mask = (probability > 0.3).astype(np.uint8) * 255
    mask = cv2.dilate(mask, np.ones((3, 3), dtype=np.uint8), iterations=1)
    contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    boxes: list[tuple[int, int, int, int, float]] = []
    for contour in contours[:240]:
        if cv2.contourArea(contour) < 12:
            continue
        rect = cv2.minAreaRect(contour)
        points = cv2.boxPoints(rect)
        left = int(np.floor(points[:, 0].min()))
        top = int(np.floor(points[:, 1].min()))
        right = int(np.ceil(points[:, 0].max()))
        bottom = int(np.ceil(points[:, 1].max()))
        if right - left < 4 or bottom - top < 4:
            continue
        top = max(0, top)
        left = max(0, left)
        bottom = min(probability.shape[0], bottom)
        right = min(probability.shape[1], right)
        region = probability[top:bottom, left:right]
        if region.size == 0 or float(region.mean()) < 0.35:
            continue
        area = max(1.0, float(cv2.contourArea(contour)))
        perimeter = max(1.0, float(cv2.arcLength(contour, True)))
        expansion = int(round(area * 1.5 / perimeter))
        left = max(0, left - expansion)
        top = max(0, top - expansion)
        right = min(probability.shape[1], right + expansion)
        bottom = min(probability.shape[0], bottom + expansion)
        original_left = int(round(left * width / resized_width))
        original_top = int(round(top * height / resized_height))
        original_right = int(round(right * width / resized_width))
        original_bottom = int(round(bottom * height / resized_height))
        if original_right - original_left < 4 or original_bottom - original_top < 4:
            continue
        boxes.append(
            (
                max(0, original_left),
                max(0, original_top),
                min(width, original_right),
                min(height, original_bottom),
                float(region.mean()),
            )
        )
    return _merge_boxes(boxes)


def _merge_boxes(
    boxes: list[tuple[int, int, int, int, float]],
) -> list[tuple[int, int, int, int, float]]:
    merged: list[tuple[int, int, int, int, float]] = []
    for box in sorted(boxes, key=lambda item: (item[1], item[0])):
        left, top, right, bottom, score = box
        matched = False
        for index, current in enumerate(merged):
            c_left, c_top, c_right, c_bottom, c_score = current
            vertical_overlap = min(bottom, c_bottom) - max(top, c_top)
            min_height = max(1, min(bottom - top, c_bottom - c_top))
            horizontal_gap = max(left, c_left) - min(right, c_right)
            if vertical_overlap / min_height >= 0.6 and horizontal_gap <= max(24, min_height * 2):
                merged[index] = (
                    min(left, c_left),
                    min(top, c_top),
                    max(right, c_right),
                    max(bottom, c_bottom),
                    max(score, c_score),
                )
                matched = True
                break
        if not matched:
            merged.append(box)
    return sorted(merged, key=lambda item: (round(item[1] / 24), item[0]))


def _decode_ctc(logits: np.ndarray, keys: list[str]) -> tuple[str, float]:
    if logits.ndim == 3:
        logits = logits[0]
    if logits.ndim != 2 or logits.shape[0] == 0:
        return "", 0.0
    classes = logits.shape[1]
    blank_index = 0 if len(keys) < classes else -1
    indices = logits.argmax(axis=1)
    scores = logits.max(axis=1)
    chars: list[str] = []
    char_scores: list[float] = []
    previous = -1
    for index, score in zip(indices.tolist(), scores.tolist()):
        if index == blank_index:
            previous = index
            continue
        if index == previous:
            continue
        key_index = index - 1 if blank_index >= 0 else index
        if 0 <= key_index < len(keys):
            chars.append(keys[key_index])
            char_scores.append(float(score))
        previous = index
    if not chars:
        return "", 0.0
    confidence = float(np.clip(np.mean(char_scores), 0.0, 1.0))
    return "".join(chars).strip(), confidence


def _recognize_crop(
    rgb: np.ndarray,
    box: tuple[int, int, int, int],
    recognition_path: Path,
    keys: list[str],
) -> tuple[str, float]:
    left, top, right, bottom = box
    crop = rgb[top:bottom, left:right]
    if crop.size == 0:
        return "", 0.0
    crop_height, crop_width = crop.shape[:2]
    target_height = 48
    target_width = max(16, int(round(crop_width * target_height / max(1, crop_height))))
    target_width = min(960, target_width)
    resized = cv2.resize(crop, (target_width, target_height), interpolation=cv2.INTER_LINEAR)
    input_tensor = _normalize_recognition(resized)
    session = _session(recognition_path)
    input_name = session.get_inputs()[0].name
    output = session.run(None, {input_name: input_tensor})[0]
    return _decode_ctc(np.asarray(output), keys)


def run_onnx_ocr(
    image: Image.Image,
    models: OcrModelPaths,
) -> list[OnnxText]:
    rgb = np.asarray(image.convert("RGB"))
    keys = _load_keys(models.keys)
    boxes = _detect_boxes(rgb, models.detection)
    results: list[OnnxText] = []
    for left, top, right, bottom, detection_score in boxes:
        text, recognition_score = _recognize_crop(
            rgb, (left, top, right, bottom), models.recognition, keys
        )
        if not text:
            continue
        results.append(
            OnnxText(
                text=text,
                confidence=min(1.0, max(0.0, recognition_score * 0.75 + detection_score * 0.25)),
                left=float(left),
                top=float(top),
                right=float(right),
                bottom=float(bottom),
            )
        )
    return results
