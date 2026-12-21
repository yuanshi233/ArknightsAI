import base64
import io
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Literal

from PIL import Image, ImageOps, UnidentifiedImageError

from .knowledge import ThemePack, read_json
from .state import Contract, Id, Probability, VisibleOption

MAX_IMAGE_BYTES = 16 * 1024 * 1024
MAX_PIXELS = 16_000_000


class Recognition(Contract):
    text: str
    confidence: Probability
    bounds: tuple[int, int, int, int]


def find_tesseract() -> str | None:
    executable = shutil.which("tesseract")
    if executable is not None:
        return executable
    candidates = []
    if local_app_data := os.environ.get("LOCALAPPDATA"):
        candidates.append(Path(local_app_data) / "Programs/Tesseract-OCR/tesseract.exe")
    for variable in ("ProgramFiles", "ProgramFiles(x86)"):
        if program_files := os.environ.get(variable):
            candidates.append(Path(program_files) / "Tesseract-OCR/tesseract.exe")
    return next((str(path) for path in candidates if path.is_file()), None)


def _run_ocr(
    image: Image.Image,
    language: str,
    psm: str,
    *,
    whitelist: str | None = None,
) -> tuple[list[Recognition], str]:
    engine = find_tesseract()
    if engine is None:
        return [], "ocr_not_installed"
    with tempfile.TemporaryDirectory(prefix="arknights-ocr-") as tmp:
        path = Path(tmp) / "input.png"
        image.save(path)
        command = [engine, str(path), "stdout", "-l", language, "--psm", psm, "tsv"]
        if whitelist is not None:
            command.extend(["-c", f"tessedit_char_whitelist={whitelist}"])
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                timeout=12,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.TimeoutExpired):
            return [], "ocr_failed"
    if result.returncode != 0:
        return [], "ocr_failed"
    lines = {}
    for line in result.stdout.decode("utf-8", errors="replace").splitlines()[1:]:
        row = line.split("\t", 11)
        if len(row) != 12 or row[0] != "5" or not row[11].strip():
            continue
        try:
            x, y, width, height = map(int, row[6:10])
            word = Recognition(
                text=row[11],
                confidence=max(0.0, min(1.0, float(row[10]) / 100)),
                bounds=(x, y, x + width, y + height),
            )
        except ValueError:
            continue
        lines.setdefault(tuple(row[1:5]), []).append(word)
    return [
        Recognition(
            text=" ".join(word.text for word in words),
            confidence=min(word.confidence for word in words),
            bounds=(
                min(w.bounds[0] for w in words),
                min(w.bounds[1] for w in words),
                max(w.bounds[2] for w in words),
                max(w.bounds[3] for w in words),
            ),
        )
        for words in lines.values()
    ], "ok"


def _extract_text(image: Image.Image, language: str) -> tuple[list[Recognition], str]:
    rows, status = _run_ocr(image, language, "11")
    return rows[:200], status


def _find_yellow_bar(image: Image.Image) -> tuple[int, int, int, int] | None:
    rgb = image.convert("RGB")
    width, height = rgb.size
    pixels = rgb.load()
    start_y, end_y = max(0, int(height * 0.02)), min(height, int(height * 0.22))

    def is_yellow(x: int, y: int) -> bool:
        red, green, blue = pixels[x, y]
        return red >= 210 and green >= 160 and blue <= 80 and red - blue >= 140

    best_length, best_x1, best_x2, best_y = 0, 0, 0, 0
    for y in range(start_y, end_y):
        run_start = 0
        for x in range(width):
            if not is_yellow(x, y):
                continue
            if x == 0 or not is_yellow(x - 1, y):
                run_start = x
            run_length = x - run_start + 1
            if run_length > best_length:
                best_length, best_x1, best_x2, best_y = run_length, run_start, x, y
    if best_length < max(24, int(width * 0.06)):
        return None

    def covered(row: int) -> float:
        count = sum(is_yellow(x, row) for x in range(best_x1, best_x2 + 1))
        return count / best_length

    top = bottom = best_y
    while top > start_y and covered(top - 1) >= 0.8:
        top -= 1
    while bottom + 1 < end_y and covered(bottom + 1) >= 0.8:
        bottom += 1
    if bottom - top < max(8, int(height * 0.01)):
        return None
    return best_x1, top, best_x2, bottom


def _extract_hope_field(image: Image.Image, language: str) -> dict | None:
    if "chi_sim" not in language:
        return None
    bar = _find_yellow_bar(image)
    if bar is None:
        return None
    width, height = image.size
    x1, y1, x2, y2 = bar
    label_box = (
        max(0, x1 - round(width * 0.05125)),
        max(0, y1 - 5),
        min(width, x1 - round(width * 0.003)),
        min(height, y2 + 5),
    )
    value_box = (
        min(width, x2 + 1),
        max(0, y1 - 5),
        min(width, x2 + 1 + int(width * 0.022)),
        min(height, y2 + 5),
    )
    if label_box[2] <= label_box[0] or value_box[2] <= value_box[0]:
        return None

    label_gray = ImageOps.grayscale(image.crop(label_box))
    label_crop = label_gray.resize(
        (label_gray.width * 3, label_gray.height * 3), Image.Resampling.BICUBIC
    )
    label_crop = ImageOps.autocontrast(label_crop).point(lambda value: 255 if value > 140 else 0)
    label_rows, label_status = _run_ocr(label_crop, language, "7")
    label_text = "".join("".join(row.text.split()) for row in label_rows)
    if label_status != "ok" or "希望" not in label_text:
        return None

    value_gray = ImageOps.autocontrast(ImageOps.grayscale(image.crop(value_box)))
    value_crop = value_gray.point(lambda value: 255 if value > 90 else 0).resize(
        (value_gray.width * 3, value_gray.height * 3), Image.Resampling.BICUBIC
    )
    value_rows, value_status = _run_ocr(value_crop, "eng", "10", whitelist="0123456789")
    value_text = "".join("".join(row.text.split()) for row in value_rows)
    if value_status != "ok" or not value_text.isdigit() or len(value_text) > 4:
        return None

    left = value_box[0] + min(row.bounds[0] for row in value_rows) // 3
    top = value_box[1] + min(row.bounds[1] for row in value_rows) // 3
    right = value_box[0] + max(row.bounds[2] for row in value_rows) // 3
    bottom = value_box[1] + max(row.bounds[3] for row in value_rows) // 3
    confidence = min(
        min(row.confidence for row in label_rows),
        min(row.confidence for row in value_rows),
    )
    return {
        "value": int(value_text),
        "confidence": confidence,
        "bounds": (left, top, right, bottom),
        "provenance": "inferred",
    }


def inspect_image(
    path: Path,
    pack: ThemePack | None,
    language: Literal["eng", "chi_sim", "eng+chi_sim"],
    *,
    include_preview: bool = False,
):
    if not path.is_file():
        raise ValueError("image must be a local file")
    try:
        with Image.open(
            io.BytesIO(read_json(path, MAX_IMAGE_BYTES)), formats=["PNG", "JPEG"]
        ) as photo:
            width, height = photo.size
            if not (
                320 <= width <= 7680 and 180 <= height <= 4320 and width * height <= MAX_PIXELS
            ):
                raise ValueError("image dimensions are out of range")
            if getattr(photo, "n_frames", 1) != 1:
                raise ValueError("expected a still image")
            oriented = ImageOps.exif_transpose(photo)
            image = oriented.convert("L")
            preview = None
            if include_preview:
                thumbnail = oriented.convert("RGB")
                thumbnail.thumbnail((1280, 720))
                with io.BytesIO() as output:
                    thumbnail.save(output, format="JPEG", quality=85)
                    preview = "data:image/jpeg;base64," + base64.b64encode(
                        output.getvalue()
                    ).decode("ascii")
    except (Image.DecompressionBombError, UnidentifiedImageError, OSError) as exc:
        raise ValueError("expected a valid PNG or JPEG screenshot") from exc
    normalized = ImageOps.autocontrast(image)
    rows, status = _extract_text(normalized, language)
    fields = {}
    for line in rows:
        for name, pattern in {
            "floor": r"(?:楼层|floor)\s*[:：]?\s*(\d{1,3})\b",
            "life": r"(?:生命|life|hp)\s*[:：]?\s*(\d{1,3})\b",
            "hope": r"(?:希望|hope)\s*[:：]?\s*(\d{1,3})\b",
            "ingots": r"(?:源石锭|ingots?)\s*[:：]?\s*(\d{1,4})\b",
        }.items():
            match = re.search(pattern, line.text, re.IGNORECASE)
            if match and (name not in fields or line.confidence > fields[name]["confidence"]):
                fields[name] = {
                    "value": int(match.group(1)),
                    "confidence": line.confidence,
                    "bounds": line.bounds,
                    "provenance": "inferred",
                }
    if status == "ok" and "hope" not in fields:
        hope = _extract_hope_field(oriented, language)
        if hope is not None:
            fields["hope"] = hope
    options: list[tuple[Id, str, Recognition]] = []
    if pack is not None:
        for entry_id, entry in pack.entries.items():
            if entry.kind not in ("operator", "node", "collectible"):
                continue
            label = "".join(entry.label.lower().split())
            for line in rows:
                if label and label in "".join(line.text.lower().split()):
                    options.append((entry_id, entry.label, line))
                    break
    return {
        "size": [image.width, image.height],
        "status": status,
        **({"preview": preview} if include_preview else {}),
        "fields": fields,
        "text": [row.model_dump(mode="json") for row in rows],
        "options": [
            {
                "option": VisibleOption(instance_id=f"ocr.{idx}", target_id=entry_id).model_dump(),
                "label": label,
                "confidence": line.confidence,
                "bounds": line.bounds,
            }
            for idx, (entry_id, label, line) in enumerate(options)
        ],
    }
