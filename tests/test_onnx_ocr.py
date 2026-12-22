from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from arknights_ai.config import OcrConfig
from arknights_ai.recognizers import ocr
from arknights_ai.recognizers.onnx_ocr import (
    OnnxText,
    _decode_ctc,
    _merge_boxes,
    find_ocr_models,
)


def make_model_tree(root: Path, name: str = "PaddleOCR") -> Path:
    model_dir = root / "common" / "ocr" / name
    (model_dir / "det").mkdir(parents=True)
    (model_dir / "rec").mkdir(parents=True)
    (model_dir / "det" / "inference.onnx").write_bytes(b"fixture")
    (model_dir / "rec" / "inference.onnx").write_bytes(b"fixture")
    (model_dir / "rec" / "keys.txt").write_text("a\nb\nc\n", encoding="utf-8")
    return model_dir


def test_find_ocr_models_prefers_requested_language_tree(tmp_path):
    cjk = make_model_tree(tmp_path, "PaddleOCR")
    ascii_model = make_model_tree(tmp_path, "PaddleCharOCR")

    assert find_ocr_models(tmp_path).recognition.parent.parent == cjk
    assert find_ocr_models(tmp_path, prefer_ascii=True).recognition.parent.parent == ascii_model
    assert find_ocr_models(tmp_path / "missing") is None


def test_decode_ctc_collapses_blanks_and_repeats():
    keys = ["a", "b", "c"]
    logits = np.zeros((6, 4), dtype=np.float32)
    for step, index in enumerate([1, 1, 0, 2, 2, 3]):
        logits[step, index] = 1.0
    text, confidence = _decode_ctc(logits, keys)
    assert text == "abc"
    assert confidence == 1.0
    assert _decode_ctc(np.zeros((0, 4), dtype=np.float32), keys) == ("", 0.0)


def test_merge_boxes_joins_nearby_fragments():
    boxes = [
        (10, 20, 30, 44, 0.9),
        (32, 21, 58, 44, 0.8),
        (10, 120, 40, 144, 0.7),
    ]
    merged = _merge_boxes(boxes)
    assert len(merged) == 2
    assert merged[0][:4] == (10, 20, 58, 44)


def test_run_ocr_uses_onnx_when_tesseract_missing(monkeypatch, tmp_path):
    make_model_tree(tmp_path)
    monkeypatch.setattr(ocr, "find_tesseract", lambda config=None: None)

    def fake_onnx(image, models):
        return [
            OnnxText(
                text="开始探索",
                confidence=0.93,
                left=10.0,
                top=20.0,
                right=120.0,
                bottom=50.0,
            )
        ]

    monkeypatch.setattr("arknights_ai.recognizers.onnx_ocr.run_onnx_ocr", fake_onnx)
    result = ocr.run_ocr(
        Image.new("RGB", (320, 180)),
        OcrConfig(model_dir=tmp_path),
    )
    assert result.status == "ok"
    assert [line.text for line in result.lines] == ["开始探索"]
    assert result.lines[0].confidence == 0.93


def test_run_ocr_reports_missing_model_dir(monkeypatch):
    monkeypatch.setattr(ocr, "find_tesseract", lambda config=None: None)
    result = ocr.run_ocr(
        Image.new("RGB", (320, 180)),
        OcrConfig(),
    )
    assert result.status == "ocr_not_installed"
