from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from PIL import Image

from ..config import OcrConfig
from ..protocol import Bounds

OcrStatus = Literal["ok", "empty", "ocr_not_installed", "ocr_failed"]


@dataclass(frozen=True)
class TextLine:
    text: str
    confidence: float
    left: float
    top: float
    right: float
    bottom: float

    def bounds(self, width: int, height: int) -> Bounds:
        width = max(1, int(width))
        height = max(1, int(height))
        left = max(0, min(width - 1, self.left))
        top = max(0, min(height - 1, self.top))
        right = max(left + 1, min(float(width), self.right))
        bottom = max(top + 1, min(float(height), self.bottom))
        x = left / width
        y = top / height
        element_width = max(0.001, min(1.0 - x, (right - left) / width))
        element_height = max(0.001, min(1.0 - y, (bottom - top) / height))
        return Bounds(
            x=min(0.999, max(0.0, x)),
            y=min(0.999, max(0.0, y)),
            width=min(element_width, 1.0 - min(0.999, max(0.0, x))),
            height=min(element_height, 1.0 - min(0.999, max(0.0, y))),
        )


@dataclass
class OCRResult:
    status: OcrStatus
    lines: list[TextLine] = field(default_factory=list)
    language: str = "chi_sim"
    error: str | None = None


def find_tesseract(config: OcrConfig | None = None) -> str | None:
    candidates: list[str] = []
    if config is not None and config.tesseract_path:
        candidates.append(str(config.tesseract_path))
    env_override = os.environ.get("TESSERACT_PATH", "").strip()
    if env_override:
        candidates.append(env_override)
    executable = shutil.which("tesseract")
    if executable:
        candidates.append(executable)
    if local := os.environ.get("LOCALAPPDATA"):
        candidates.append(str(Path(local) / "Programs" / "Tesseract-OCR" / "tesseract.exe"))
    for variable in ("ProgramFiles", "ProgramFiles(x86)"):
        if program_files := os.environ.get(variable):
            candidates.append(str(Path(program_files) / "Tesseract-OCR" / "tesseract.exe"))
    for candidate in candidates:
        path = Path(candidate)
        if path.is_file():
            return str(path)
    return None


def _parse_tsv(data: bytes, width: int, height: int) -> list[TextLine]:
    grouped: dict[tuple[str, ...], list[tuple[int, int, int, int, float, str]]] = {}
    for row in data.decode("utf-8", errors="replace").splitlines()[1:]:
        parts = row.split("\t", 11)
        if len(parts) != 12 or parts[0] != "5":
            continue
        text = parts[11].strip()
        if not text:
            continue
        try:
            left, top, box_width, box_height = map(int, parts[6:10])
            confidence = max(0.0, min(1.0, float(parts[10]) / 100.0))
        except ValueError:
            continue
        key = tuple(parts[1:5])
        grouped.setdefault(key, []).append(
            (left, top, left + box_width, top + box_height, confidence, text)
        )
    lines: list[TextLine] = []
    for values in grouped.values():
        ordered = sorted(values, key=lambda item: item[0])
        text = " ".join(item[5] for item in ordered).strip()
        confidence = sum(item[4] for item in ordered) / len(ordered)
        lines.append(
            TextLine(
                text=text,
                confidence=confidence,
                left=float(min(item[0] for item in ordered)),
                top=float(min(item[1] for item in ordered)),
                right=float(max(item[2] for item in ordered)),
                bottom=float(max(item[3] for item in ordered)),
            )
        )
    lines.sort(key=lambda item: (round(item.top / max(1, height), 2), item.left))
    return lines


def run_ocr(image: Image.Image, config: OcrConfig | None = None) -> OCRResult:
    config = config or OcrConfig()
    executable = find_tesseract(config)
    if executable is None:
        return _run_onnx_fallback(image, config)
    width, height = image.size
    with tempfile.TemporaryDirectory(prefix="arknights-ocr-") as tmp:
        path = Path(tmp) / "frame.png"
        image.convert("RGB").save(path)
        command = [
            executable,
            str(path),
            "stdout",
            "-l",
            config.language,
            "--psm",
            "11",
            "tsv",
        ]
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                timeout=12,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return OCRResult(
                status="ocr_failed",
                language=config.language,
                error=type(exc).__name__,
            )
    if result.returncode != 0:
        fallback = _run_onnx_fallback(image, config)
        if fallback.status in ("ok", "empty"):
            return fallback
        return OCRResult(
            status="ocr_failed", language=config.language, error=f"exit_{result.returncode}"
        )
    lines = _parse_tsv(result.stdout, width, height)
    return OCRResult(
        status="ok" if lines else "empty",
        lines=lines,
        language=config.language,
    )


def _run_onnx_fallback(image: Image.Image, config: OcrConfig) -> OCRResult:
    if config.model_dir is None:
        return OCRResult(status="ocr_not_installed", language=config.language)
    try:
        from .onnx_ocr import find_ocr_models, run_onnx_ocr
    except ImportError:
        return OCRResult(status="ocr_not_installed", language=config.language)
    prefer_ascii = config.language.strip().lower() in {"eng", "en"}
    models = find_ocr_models(Path(config.model_dir), prefer_ascii=prefer_ascii)
    if models is None:
        return OCRResult(status="ocr_not_installed", language=config.language)
    try:
        results = run_onnx_ocr(image, models)
    except Exception as exc:
        return OCRResult(status="ocr_failed", language=config.language, error=type(exc).__name__)
    lines = [
        TextLine(
            text=item.text,
            confidence=item.confidence,
            left=item.left,
            top=item.top,
            right=item.right,
            bottom=item.bottom,
        )
        for item in results
    ]
    return OCRResult(
        status="ok" if lines else "empty",
        lines=lines,
        language=config.language,
    )
