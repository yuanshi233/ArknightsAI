from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from PIL import Image

from . import win32
from .config import AppConfig
from .protocol import (
    BattleState,
    Element,
    ElementKind,
    Observation,
    ScreenKind,
    WindowInfo,
)
from .recognizers.battle import parse_battle
from .recognizers.ocr import OCRResult, run_ocr
from .recognizers.templates import match_templates, template_label
from .recognizers.text import (
    classify_screen,
    compact,
    extract_elements,
    parse_resources,
)


def _coerce_window(window: WindowInfo | dict[str, Any] | None, image: Image.Image) -> WindowInfo:
    if isinstance(window, WindowInfo):
        return window
    if isinstance(window, dict):
        return WindowInfo(
            title=str(window.get("title") or win32.GAME_TITLE),
            width=int(window.get("width") or image.width),
            height=int(window.get("height") or image.height),
            dpi_scale=float(window.get("dpi_scale") or 1.0),
            foreground=bool(window.get("foreground", True)),
        )
    return WindowInfo(width=image.width, height=image.height, foreground=True)


def _image_hash(image: Image.Image) -> str:
    rgb = image.convert("RGB")
    digest = hashlib.sha256()
    digest.update(rgb.width.to_bytes(4, "big"))
    digest.update(rgb.height.to_bytes(4, "big"))
    digest.update(rgb.tobytes())
    return digest.hexdigest()


def _template_elements(
    image: Image.Image,
    config: AppConfig,
) -> tuple[list[Element], list[str]]:
    asset_dir = Path(config.asset_dir) if config.asset_dir else None
    if asset_dir is None or not asset_dir.is_dir():
        return [], []
    matches = match_templates(image, asset_dir, theme=config.theme.value, limit=24)
    elements: list[Element] = []
    evidence: list[str] = []
    for index, match in enumerate(matches[:32]):
        label = template_label(match.name)
        if label is None:
            continue
        elements.append(
            Element(
                id=f"template-{index}-{match.name[:40]}",
                kind=ElementKind.BUTTON,
                label=label,
                bounds=match.bounds,
                confidence=match.confidence,
                data={
                    "source": "template",
                    "asset": match.name,
                },
            )
        )
        evidence.append(f"template:{match.name}={match.confidence:.2f}")
    return elements, evidence


def recognize_image(
    image: Image.Image,
    config: AppConfig,
    run_id: str,
    seq: int,
    window: WindowInfo | dict[str, Any] | None = None,
) -> Observation:
    if image.mode != "RGB":
        image = image.convert("RGB")
    window_info = _coerce_window(window, image)
    try:
        ocr_config = config.ocr.model_copy(
            update={"model_dir": config.ocr.model_dir or config.asset_dir}
        )
        ocr_result = run_ocr(image, ocr_config)
    except Exception as exc:
        ocr_result = OCRResult(
            status="ocr_failed",
            language=config.ocr.language,
            error=type(exc).__name__,
        )
    lines = ocr_result.lines
    screen, confidence, screen_evidence, theme = classify_screen(lines, config)
    resources, resource_unknown, resource_evidence = parse_resources(lines)
    elements = extract_elements(
        lines,
        screen,
        window_info.width or image.width,
        window_info.height or image.height,
    )
    template_elements: list[Element] = []
    template_evidence: list[str] = []
    if not elements or screen in {
        ScreenKind.UNKNOWN,
        ScreenKind.ANIMATION,
        ScreenKind.CONFIRM,
        ScreenKind.SETTLEMENT,
        ScreenKind.BATTLE_RESULT,
    }:
        template_elements, template_evidence = _template_elements(image, config)
    existing_ids = {element.id for element in elements}
    for element in template_elements:
        if element.id not in existing_ids:
            elements.append(element)
            existing_ids.add(element.id)

    battle: BattleState | None = None
    evidence = [
        f"ocr:{ocr_result.status}",
        f"screen:{screen.value}",
        *screen_evidence,
        *resource_evidence,
        *template_evidence,
    ]
    if ocr_result.error:
        evidence.append(f"ocr_error:{ocr_result.error}")
    if screen is ScreenKind.BATTLE:
        battle, tile_elements, battle_evidence = parse_battle(lines, elements, image)
        for element in tile_elements:
            if element.id not in existing_ids:
                elements.append(element)
                existing_ids.add(element.id)
        evidence.extend(battle_evidence)
    sample_texts = [compact(line.text)[:60] for line in lines[:16] if compact(line.text)]
    evidence.extend(f"text:{text}" for text in sample_texts)
    if ocr_result.status not in ("ok", "empty") and screen is ScreenKind.UNKNOWN:
        confidence = 0.0
    unknown_fields = list(resource_unknown)
    notes: list[str] = []
    if ocr_result.status not in ("ok", "empty"):
        notes.append(f"ocr_unavailable:{ocr_result.status}")
    if not lines and screen is ScreenKind.UNKNOWN:
        notes.append("no_reliable_visual_evidence")
    return Observation(
        run_id=run_id,
        seq=seq,
        captured_at=datetime.now(UTC),
        window=window_info,
        screen=screen,
        confidence=confidence,
        theme_hint=theme.value if theme is not None else None,
        elements=elements[:220],
        resources=resources,
        battle=battle,
        evidence=evidence[:200],
        unknown_fields=unknown_fields,
        frame_hash=_image_hash(image),
        notes=notes,
    )


def capture_observation(config: AppConfig, run_id: str, seq: int) -> Observation:
    image, window = win32.capture_game_image()
    return recognize_image(image, config, run_id, seq, window)
