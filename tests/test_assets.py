from __future__ import annotations

import json
from pathlib import Path

import pytest

from arknights_ai import assets
from arknights_ai.backend import BackendSession
from arknights_ai.config import AppConfig, Theme


def make_maa_resource(root: Path) -> Path:
    resource = root / "resource"
    (resource / "tasks").mkdir(parents=True)
    (resource / "tasks" / "roguelike.json").write_text(
        json.dumps({"task": {"action": "Click", "rect": [1, 2, 3, 4]}}),
        encoding="utf-8",
    )
    (resource / "roguelike" / "Phantom").mkdir(parents=True)
    (resource / "roguelike" / "Phantom" / "recruitment.json").write_text(
        '{"operators": ["维什戴尔"]}', encoding="utf-8"
    )
    (resource / "roguelike" / "JieGarden").mkdir(parents=True)
    (resource / "roguelike" / "JieGarden" / "map.json").write_text(
        json.dumps({"nodes": [], "coins": 3}), encoding="utf-8"
    )
    (resource / "template").mkdir()
    (resource / "template" / "start.png").write_bytes(b"not-a-real-png")
    (resource / "PaddleOCR").mkdir()
    (resource / "PaddleOCR" / "det.onnx").write_bytes(b"fixture-model")
    (resource / "Arknights-Tile-Pos").mkdir()
    (resource / "Arknights-Tile-Pos" / "overview.json").write_text(
        '{"tiles": []}', encoding="utf-8"
    )
    (resource / "private").mkdir()
    (resource / "private" / "secret.txt").write_text("skip", encoding="utf-8")
    return resource


def test_import_maa_resource_normalizes_and_writes_manifest(tmp_path) -> None:
    resource = make_maa_resource(tmp_path / "maa")
    output = tmp_path / "out"
    result = assets.import_maa_resource(
        resource,
        output,
        region="cn",
        game_version="2.5.0",
        license_name="fixture-license",
        commit="abc123",
    )

    pack_dir = Path(result["pack_dir"])
    manifest_path = Path(result["manifest_path"])
    assert manifest_path == pack_dir / "manifest.json"
    assert result["region"] == "cn"
    assert result["game_version"] == "2.5.0"
    assert result["themes"] == ["JieGarden", "Phantom"]
    assert result["redistribution"] == "verified"
    assert result["license"] == "fixture-license"
    assert (pack_dir / "Phantom" / "recruitment.json").is_file()
    assert (pack_dir / "JieGarden" / "map.json").is_file()
    assert (pack_dir / "common" / "tasks" / "roguelike.json").is_file()
    assert (pack_dir / "common" / "templates" / "start.png").read_bytes() == b"not-a-real-png"
    assert (pack_dir / "common" / "ocr" / "PaddleOCR" / "det.onnx").is_file()
    assert (pack_dir / "common" / "map" / "overview.json").is_file()
    assert "private/secret.txt" in result["skipped"]
    normalized = json.loads((pack_dir / "common" / "tasks" / "roguelike.json").read_text())
    assert normalized["task"]["rect"] == [1, 2, 3, 4]

    loaded = assets.load_pack(pack_dir)
    assert loaded.pack_id == "cn-2.5.0"
    assert loaded.content_hash == result["content_hash"]
    assert {item.path for item in loaded.files} == {item["path"] for item in result["files"]}


def test_load_pack_detects_tampering(tmp_path) -> None:
    resource = make_maa_resource(tmp_path / "maa")
    result = assets.import_maa_resource(
        resource,
        tmp_path / "out",
        region="cn",
        game_version="2.5.0",
        license_name="fixture-license",
    )
    pack_dir = Path(result["pack_dir"])
    target = pack_dir / "Phantom" / "recruitment.json"
    target.write_text('{"operators": ["tampered"]}', encoding="utf-8")
    with pytest.raises(ValueError, match="checksum mismatch"):
        assets.load_pack(pack_dir)


def test_load_pack_rejects_path_traversal(tmp_path) -> None:
    pack_dir = tmp_path / "pack"
    pack_dir.mkdir()
    manifest = {
        "schema_version": 1,
        "pack_id": "bad",
        "source": "fixture",
        "region": "cn",
        "game_version": "1",
        "files": [
            {
                "path": "../escape.json",
                "sha256": "0" * 64,
                "size": 0,
                "category": "rule",
            }
        ],
        "skipped": [],
        "content_hash": "0" * 64,
    }
    (pack_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="unsafe asset path"):
        assets.load_pack(pack_dir)


def test_find_pack_filters_by_theme_and_version(tmp_path) -> None:
    resource = make_maa_resource(tmp_path / "maa")
    output = tmp_path / "out"
    assets.import_maa_resource(resource, output, region="cn", game_version="1.0")
    found = assets.find_pack(output, "JieGarden", region="cn", game_version="1.0")
    assert found is not None
    pack_dir, manifest = found
    assert manifest.region == "cn"
    assert pack_dir.name == "1.0"
    assert assets.find_pack(output, "Sami") is None
    assert assets.find_pack(output, "JieGarden", region="jp") is None


def test_import_rejects_missing_or_empty_resource(tmp_path) -> None:
    with pytest.raises(ValueError, match="does not exist"):
        assets.import_maa_resource(tmp_path / "missing", tmp_path / "out")
    empty = tmp_path / "empty"
    empty.mkdir()
    (empty / "unknown.txt").write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match="no supported"):
        assets.import_maa_resource(empty, tmp_path / "out")


def test_import_skips_nested_regional_resource_overlays(tmp_path) -> None:
    resource = make_maa_resource(tmp_path / "maa")
    nested = resource / "global" / "YoStarEN" / "resource" / "tasks"
    nested.mkdir(parents=True)
    (nested / "tasks.json").write_text('{"nested": true}', encoding="utf-8")

    result = assets.import_maa_resource(
        resource,
        tmp_path / "out",
        region="cn",
        game_version="2.5.1",
        license_name="fixture-license",
    )

    paths = {item["path"] for item in result["files"]}
    assert "common/tasks/tasks.json" not in paths
    assert "common/tasks/roguelike.json" in paths
    assert "global/YoStarEN/resource/tasks/tasks.json" in result["skipped"]
    assert len(paths) == len([item["path"] for item in result["files"]])


def test_backend_validates_configured_pack_region_and_version(tmp_path) -> None:
    resource = make_maa_resource(tmp_path / "maa")
    output = tmp_path / "out"
    assets.import_maa_resource(
        resource,
        output,
        region="cn",
        game_version="2.6.0",
        license_name="fixture-license",
    )
    valid = AppConfig(
        theme=Theme.PHANTOM,
        asset_dir=output,
        asset_region="cn",
        asset_game_version="2.6.0",
    )
    session = BackendSession(valid, provider="mock")
    assert session.pack_id == "cn-2.6.0"

    mismatch = valid.model_copy(update={"asset_game_version": "9.9.9"})
    with pytest.raises(ValueError, match="asset_pack_mismatch"):
        BackendSession(mismatch, provider="mock")
