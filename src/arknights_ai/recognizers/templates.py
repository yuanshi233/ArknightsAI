from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from ..protocol import Bounds


@dataclass(frozen=True)
class TemplateMatch:
    name: str
    confidence: float
    bounds: Bounds
    asset_path: str


TEMPLATE_LABELS: tuple[tuple[str, str], ...] = (
    ("Abandon", "放弃"),
    ("Continue", "继续"),
    ("Confirm", "确认"),
    ("StartExplore", "开始探索"),
    ("EnterAfterRecruit", "继续"),
    ("Skip", "跳过"),
    ("CloseEvent", "关闭"),
    ("CloseCollection", "关闭"),
    ("ChooseDifficulty", "选择难度"),
    ("Settlement", "结算"),
    ("GamePass", "通关成功"),
    ("MissionFailed", "探索失败"),
    ("Restart", "重开"),
    ("Refresh", "刷新"),
    ("LeaveTrader", "离开"),
    ("Buy", "购买"),
    ("RecruitConfirm", "确认招募"),
    ("ConfirmRecruit", "确认招募"),
)
LABEL_PRIORITY = {token: index for index, (token, _label) in enumerate(TEMPLATE_LABELS)}


def template_label(name: str) -> str | None:
    lowered = name.casefold()
    for token, label in TEMPLATE_LABELS:
        if token.casefold() in lowered:
            return label
    return None


def _template_priority(path: Path) -> tuple[int, str]:
    name = path.stem.casefold()
    best = len(TEMPLATE_LABELS)
    for token, _label in TEMPLATE_LABELS:
        if token.casefold() in name:
            best = min(best, LABEL_PRIORITY[token])
    return best, name


def list_templates(
    asset_dir: Path | None,
    *,
    theme: str | None = None,
    limit: int = 200,
) -> list[Path]:
    if asset_dir is None:
        return []
    files: list[Path] = []
    for directory_name in ("templates", "template", "images"):
        directory = asset_dir / directory_name
        if directory.is_dir():
            files.extend(sorted(directory.rglob("*.png")))
    for pack in sorted(asset_dir.glob("packs/*/*/common/templates")):
        roguelike = pack / "Roguelike"
        if roguelike.is_dir():
            if theme:
                theme_dir = roguelike / theme
                if theme_dir.is_dir():
                    files.extend(sorted(theme_dir.glob("*.png")))
            base_dir = roguelike / "base"
            if base_dir.is_dir():
                files.extend(sorted(base_dir.glob("*.png")))
        for directory_name in ("ReturnButton", "Award", "StageNavigation"):
            directory = pack / directory_name
            if directory.is_dir():
                files.extend(sorted(directory.glob("*.png")))
        files.extend(sorted(pack.glob("*.png")))
    unique: list[Path] = []
    seen: set[Path] = set()
    seen_stems: set[str] = set()
    for path in files:
        resolved = path.resolve()
        if resolved in seen or path.stem.casefold() in seen_stems:
            continue
        seen.add(resolved)
        seen_stems.add(path.stem.casefold())
        unique.append(path)
    unique.sort(key=_template_priority)
    return unique[: max(1, limit)]


def match_templates(
    image: Image.Image,
    asset_dir: Path | None,
    *,
    threshold: float = 0.82,
    theme: str | None = None,
    limit: int = 200,
) -> list[TemplateMatch]:
    templates = list_templates(asset_dir, theme=theme, limit=limit)
    if not templates:
        return []
    try:
        import cv2
        import numpy as np
    except ImportError:
        return []
    rgb = image.convert("RGB")
    source = cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2BGR)
    source_height, source_width = source.shape[:2]
    match_scale = 0.4 if source_width >= 640 else 1.0
    if match_scale != 1.0:
        source = cv2.resize(
            source,
            (
                max(1, int(round(source_width * match_scale))),
                max(1, int(round(source_height * match_scale))),
            ),
            interpolation=cv2.INTER_AREA,
        )
    match_height, match_width = source.shape[:2]
    matches: list[TemplateMatch] = []
    for path in templates:
        if template_label(path.stem) is None:
            continue
        template = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if template is None:
            continue
        height, width = template.shape[:2]
        if width < 4 or height < 4 or width > source_width or height > source_height:
            continue
        scaled_template = template
        if match_scale != 1.0:
            scaled_template = cv2.resize(
                template,
                (
                    max(2, int(round(width * match_scale))),
                    max(2, int(round(height * match_scale))),
                ),
                interpolation=cv2.INTER_AREA,
            )
        try:
            result = cv2.matchTemplate(source, scaled_template, cv2.TM_CCOEFF_NORMED)
        except cv2.error:
            continue
        _, max_value, _, max_location = cv2.minMaxLoc(result)
        if max_value < threshold:
            continue
        x = max(0.0, min(0.999, max_location[0] / match_width))
        y = max(0.0, min(0.999, max_location[1] / match_height))
        match_width = max(0.001, min(1.0 - x, width / source_width))
        match_height = max(0.001, min(1.0 - y, height / source_height))
        matches.append(
            TemplateMatch(
                name=path.stem,
                confidence=float(max_value),
                bounds=Bounds(
                    x=x,
                    y=y,
                    width=match_width,
                    height=match_height,
                ),
                asset_path=str(path),
            )
        )
    return matches
