import base64
import io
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


def _extract_text(image: Image.Image, language: str) -> tuple[list[Recognition], str]:
    engine = shutil.which("tesseract")
    if engine is None:
        return [], "ocr_not_installed"
    with tempfile.TemporaryDirectory(prefix="arknights-ocr-") as tmp:
        path = Path(tmp) / "input.png"
        image.save(path)
        try:
            result = subprocess.run(
                [engine, str(path), "stdout", "-l", language, "--psm", "11", "tsv"],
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
    ][:200], "ok"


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
