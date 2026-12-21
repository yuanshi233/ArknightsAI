import json
import sys

import pytest
from PIL import Image

from arknights_ai import perception
from arknights_ai.cli import main
from arknights_ai.demo import synthetic_pack


@pytest.mark.parametrize("available", [True, False])
def test_ocr_benchmark_cli(tmp_path, monkeypatch, capsys, available):
    image = tmp_path / "sample.png"
    Image.new("RGB", (800, 450)).save(image)
    pack = tmp_path / "theme.json"
    pack.write_text(synthetic_pack().model_dump_json(), encoding="utf-8")
    manifest = tmp_path / "labels.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "dataset_id": "sample.ocr",
                "language": "eng",
                "samples": {
                    "sample.screen": {
                        "image": image.name,
                        "fields": {"hope": 4, "life": 4, "ingots": 3},
                        "options": {"operator": ["sample.operator.a"], "node": []},
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    rows = [
        perception.Recognition(text=text, confidence=0.9, bounds=(0, 0, 10, 10))
        for text in ("Hope 4", "Life 5", "示例射手", "示例休整")
    ]
    monkeypatch.setattr(
        perception,
        "_extract_text",
        lambda *_: (rows, "ok") if available else ([], "ocr_not_installed"),
    )
    db = tmp_path / "untouched.sqlite3"
    monkeypatch.setattr(
        sys, "argv", ["arknights-ai", "--db", str(db), "benchmark-ocr", str(manifest), str(pack)]
    )

    assert main() == 0
    report = json.loads(capsys.readouterr().out)
    assert not db.exists()
    assert report["theme"]["region"] == "synthetic"
    assert report["images"] == 1
    if available:
        assert report["status_counts"] == {"ok": 1}
        assert report["fields"]["hope"]["accuracy"] == 1
        assert report["fields"]["life"]["wrong"] == 1
        assert report["fields"]["ingots"]["missing"] == 1
        assert report["options"]["operator"] == {
            "matched": 0,
            "extra": 1,
            "missing": 1,
            "precision": 0,
            "recall": 0,
        }
        assert report["options"]["node"]["extra"] == 1
        assert report["options"]["node"]["recall"] is None
    else:
        assert report["status_counts"] == {"ocr_not_installed": 1}
        assert not report["fields"] and not report["options"]
