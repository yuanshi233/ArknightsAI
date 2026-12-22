from __future__ import annotations

import re
from dataclasses import dataclass

from PIL import Image, ImageFilter, ImageStat

from ..protocol import BattleOperator, BattleState, BattleTile, Element, ElementKind
from .ocr import TextLine
from .text import compact

TILE_ROI = (0.06, 0.14, 0.94, 0.74)
TILE_COLUMNS = 8
TILE_ROWS = 5


@dataclass(frozen=True)
class TileDetection:
    row: int
    col: int
    kind: str
    reachable: bool
    bounds: dict[str, float]
    confidence: float


def detect_tiles(
    image: Image.Image,
    *,
    columns: int = TILE_COLUMNS,
    rows: int = TILE_ROWS,
) -> list[TileDetection]:
    gray = image.convert("L")
    width, height = gray.size
    left = int(width * TILE_ROI[0])
    top = int(height * TILE_ROI[1])
    right = int(width * TILE_ROI[2])
    bottom = int(height * TILE_ROI[3])
    if right - left < columns * 4 or bottom - top < rows * 4:
        return []
    cell_width = (right - left) / columns
    cell_height = (bottom - top) / rows
    candidates: list[tuple[float, float, int, int]] = []
    for row in range(rows):
        for col in range(columns):
            box = (
                round(left + col * cell_width),
                round(top + row * cell_height),
                round(left + (col + 1) * cell_width),
                round(top + (row + 1) * cell_height),
            )
            if box[2] - box[0] < 2 or box[3] - box[1] < 2:
                continue
            cell = gray.crop(box)
            edges = cell.filter(ImageFilter.FIND_EDGES)
            edge_mean = ImageStat.Stat(edges).mean[0]
            deviation = ImageStat.Stat(cell).stddev[0]
            candidates.append((edge_mean, deviation, row, col))
    if not candidates:
        return []
    max_edge = max(item[0] for item in candidates)
    if max_edge < 6.0:
        return []
    threshold = max(5.5, max_edge * 0.35)
    detections: list[TileDetection] = []
    for edge_mean, deviation, row, col in candidates:
        if edge_mean < threshold or deviation < 6.0:
            continue
        confidence = max(0.0, min(1.0, edge_mean / max(1.0, max_edge)))
        x = (left + col * cell_width) / max(1, width)
        y = (top + row * cell_height) / max(1, height)
        tile_width = max(0.002, min(1.0 - x, (cell_width * 0.98) / max(1, width)))
        tile_height = max(0.002, min(1.0 - y, (cell_height * 0.98) / max(1, height)))
        detections.append(
            TileDetection(
                row=row,
                col=col,
                kind="all",
                reachable=True,
                bounds={
                    "x": min(0.999, max(0.0, x)),
                    "y": min(0.999, max(0.0, y)),
                    "width": tile_width,
                    "height": tile_height,
                },
                confidence=round(confidence, 4),
            )
        )
        if len(detections) >= 48:
            break
    return detections


def _parse_dp(text: str) -> tuple[int | None, int | None]:
    match = re.search(
        r"(?:部署费用|费用|DP)\D{0,4}(\d{1,3})(?:\s*/\s*(\d{1,3}))?",
        text,
        re.IGNORECASE,
    )
    if match is None:
        return None, None
    return int(match.group(1)), int(match.group(2)) if match.group(2) else None


def _parse_enemies(text: str) -> tuple[int | None, int | None, int | None]:
    match = re.search(
        r"(?:击败|击杀|敌人|剩余敌人)\D{0,5}(\d{1,3})(?:\s*/\s*(\d{1,3}))?",
        text,
        re.IGNORECASE,
    )
    if match is None:
        return None, None, None
    defeated = int(match.group(1))
    total = int(match.group(2)) if match.group(2) else None
    remaining = max(0, total - defeated) if total is not None else None
    return defeated, total, remaining


def parse_battle(
    lines: list[TextLine],
    elements: list[Element],
    image: Image.Image,
) -> tuple[BattleState, list[Element], list[str]]:
    text = compact("".join(line.text for line in lines))
    dp, max_dp = _parse_dp(text)
    defeated, total, remaining = _parse_enemies(text)
    speed = 1
    if any(marker in text.lower() for marker in ("3x", "三倍速")):
        speed = 3
    elif any(marker in text.lower() for marker in ("2x", "二倍速")):
        speed = 2
    paused = "暂停" in text and "继续" not in text and "恢复" not in text

    operators: list[BattleOperator] = []
    operator_names: set[str] = set()
    for element in elements:
        if element.kind is not ElementKind.OPERATOR:
            continue
        name = compact(element.label)
        if not name or name in operator_names:
            continue
        operator_names.add(name)
        operators.append(
            BattleOperator(
                id=element.id,
                name=element.label,
                available=True,
                skill_ready="就绪" in element.label or "技能" in element.label,
                element_id=element.id,
            )
        )

    tile_elements: list[Element] = []
    tiles: list[BattleTile] = []
    for detection in detect_tiles(image):
        tile_id = f"tile-r{detection.row}-c{detection.col}"
        bounds = detection.bounds
        tile_elements.append(
            Element(
                id=tile_id,
                kind=ElementKind.TILE,
                label=f"tile:{detection.row},{detection.col}",
                bounds=bounds,
                confidence=detection.confidence,
                data={
                    "source": "grid",
                    "row": detection.row,
                    "col": detection.col,
                    "kind": detection.kind,
                },
            )
        )
        tiles.append(
            BattleTile(
                id=tile_id,
                row=detection.row,
                col=detection.col,
                kind="all",
                reachable=detection.reachable,
                element_id=tile_id,
            )
        )

    evidence = [
        f"battle:dp={dp}",
        f"battle:operators={len(operators)}",
        f"battle:tiles={len(tiles)}",
        f"battle:speed={speed}",
    ]
    if total is not None:
        evidence.append(f"battle:enemies={defeated}/{total}")
    return (
        BattleState(
            active=True,
            paused=paused,
            speed=speed,
            dp=dp,
            max_dp=max_dp,
            enemies_total=total,
            enemies_defeated=defeated,
            enemies_remaining=remaining,
            operators=operators,
            tiles=tiles,
        ),
        tile_elements,
        evidence,
    )
