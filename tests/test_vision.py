from __future__ import annotations

from PIL import Image

from arknights_ai import vision
from arknights_ai.config import AppConfig
from arknights_ai.protocol import ScreenKind, WindowInfo
from arknights_ai.recognizers.ocr import OCRResult, TextLine


def line(text: str, index: int = 0) -> TextLine:
    return TextLine(
        text=text,
        confidence=0.92,
        left=100,
        top=80 + index * 50,
        right=500,
        bottom=110 + index * 50,
    )


def test_recognize_image_builds_observation_with_resources_and_elements(monkeypatch, tmp_path):
    config = AppConfig(asset_dir=tmp_path / "assets")
    lines = [
        line("开始探索", 0),
        line("集成战略", 1),
        line("希望 4", 2),
        line("生命 8/10", 3),
        line("源石锭 12", 4),
        line("楼层 2", 5),
    ]
    monkeypatch.setattr(
        vision,
        "run_ocr",
        lambda image, ocr: OCRResult(status="ok", lines=lines, language="chi_sim"),
    )
    image = Image.new("RGB", (1280, 720), "white")
    observation = vision.recognize_image(
        image,
        config,
        "run-1",
        3,
        WindowInfo(width=1280, height=720, foreground=True),
    )
    assert observation.run_id == "run-1"
    assert observation.seq == 3
    assert observation.screen is ScreenKind.ROGUELIKE_HOME
    assert observation.confidence >= 0.5
    assert observation.resources.hope == 4
    assert observation.resources.life == 8
    assert observation.resources.max_life == 10
    assert observation.resources.ingots == 12
    assert observation.resources.floor == 2
    assert any(element.label == "开始探索" for element in observation.elements)
    assert observation.battle is None
    assert any(item == "ocr:ok" for item in observation.evidence)
    assert len(observation.frame_hash) == 64


def test_recognize_image_handles_missing_ocr_safely(monkeypatch, tmp_path):
    config = AppConfig(asset_dir=tmp_path / "assets")
    monkeypatch.setattr(
        vision,
        "run_ocr",
        lambda image, ocr: OCRResult(
            status="ocr_not_installed",
            lines=[],
            language=ocr.language,
        ),
    )
    image = Image.new("RGB", (800, 600), "black")
    observation = vision.recognize_image(image, config, "run-2", 0)
    assert observation.screen is ScreenKind.UNKNOWN
    assert observation.confidence == 0.0
    assert observation.elements == []
    assert observation.battle is None
    assert "ocr_unavailable:ocr_not_installed" in observation.notes
    assert "ocr:ocr_not_installed" in observation.evidence


def test_recognize_image_failure_is_contained(monkeypatch, tmp_path):
    config = AppConfig(asset_dir=tmp_path / "assets")

    def fail(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(vision, "run_ocr", fail)
    observation = vision.recognize_image(Image.new("RGB", (800, 600)), config, "run-3", 0)
    assert observation.screen is ScreenKind.UNKNOWN
    assert "ocr_error:RuntimeError" in observation.evidence
    assert "ocr_unavailable:ocr_failed" in observation.notes


def test_recognize_battle_observation(monkeypatch, tmp_path):
    config = AppConfig(asset_dir=tmp_path / "assets")
    lines = [
        line("部署费用 12", 0),
        line("击败 3/10", 1),
        line("维什戴尔 技能就绪", 2),
    ]
    monkeypatch.setattr(
        vision,
        "run_ocr",
        lambda image, ocr: OCRResult(status="ok", lines=lines, language="chi_sim"),
    )
    image = Image.new("RGB", (1280, 720), "white")
    observation = vision.recognize_image(image, config, "run-4", 1)
    assert observation.screen is ScreenKind.BATTLE
    assert observation.battle is not None
    assert observation.battle.dp == 12
    assert observation.battle.enemies_remaining == 7
    assert len(observation.battle.operators) == 1
    assert any(item == "screen:battle" for item in observation.evidence)


def test_capture_observation_uses_capture_adapter(monkeypatch, tmp_path):
    config = AppConfig(asset_dir=tmp_path / "assets")
    image = Image.new("RGB", (640, 360), "white")
    window = WindowInfo(width=640, height=360, foreground=True, dpi_scale=1.2)
    monkeypatch.setattr(vision.win32, "capture_game_image", lambda: (image, window))
    monkeypatch.setattr(
        vision,
        "run_ocr",
        lambda image, ocr: OCRResult(status="ok", lines=[line("开始探索")], language="chi_sim"),
    )
    observation = vision.capture_observation(config, "run-5", 7)
    assert observation.seq == 7
    assert observation.window == window
    assert observation.screen is ScreenKind.ROGUELIKE_HOME
