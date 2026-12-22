from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator

from .config import Contract

MANIFEST_SCHEMA = 1
MAX_FILE_BYTES = 128 * 1024 * 1024
MAX_TOTAL_BYTES = 1024 * 1024 * 1024
THEME_NAMES = ("Phantom", "Mizuki", "Sami", "Sarkaz", "JieGarden")
_THEME_LOOKUP = {name.casefold(): name for name in THEME_NAMES}
_RISKY_NAME = re.compile(r"[^A-Za-z0-9._-]+")


class AssetFile(Contract):
    path: str = Field(min_length=1, max_length=1000)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    size: int = Field(ge=0)
    category: str = Field(min_length=1, max_length=40)
    theme: str | None = Field(default=None, max_length=40)


class PackManifest(Contract):
    schema_version: Literal[1] = MANIFEST_SCHEMA
    pack_id: str = Field(min_length=1, max_length=160)
    source: str = Field(min_length=1, max_length=2000)
    source_commit: str = Field(default="", max_length=120)
    license: str = Field(default="unverified", max_length=200)
    redistribution: Literal["verified", "unverified"] = "unverified"
    region: str = Field(min_length=1, max_length=80)
    game_version: str = Field(min_length=1, max_length=80)
    themes: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    files: list[AssetFile] = Field(default_factory=list)
    skipped: list[str] = Field(default_factory=list)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("files")
    @classmethod
    def unique_paths(cls, files: list[AssetFile]) -> list[AssetFile]:
        paths = [item.path for item in files]
        if len(paths) != len(set(paths)):
            raise ValueError("asset file paths must be unique")
        return files


def _safe_component(value: str, fallback: str) -> str:
    cleaned = _RISKY_NAME.sub("-", value.strip()).strip(".-")
    return cleaned[:80] or fallback


def _contained(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        return False
    return True


def _sha256(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            size += len(chunk)
            digest.update(chunk)
    return digest.hexdigest(), size


def _normalize_json(path: Path) -> bytes:
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, (dict, list)):
        raise ValueError("asset JSON root must be an object or array")
    return (json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _source_root(source: Path) -> Path:
    if not source.is_dir():
        raise ValueError("MAA resource directory does not exist")
    nested = source / "resource"
    if nested.is_dir() and any(
        (nested / name).exists() for name in ("tasks", "tasks.json", "roguelike", "template")
    ):
        return nested
    return source


def _classify(relative: Path, resource_root: Path) -> tuple[str, str | None, Path] | None:
    parts = relative.parts
    if not parts:
        return None
    head = parts[0].casefold()
    if head == "roguelike" and len(parts) >= 2:
        theme = _THEME_LOOKUP.get(parts[1].casefold())
        if theme is None or len(parts) < 3:
            return None
        return f"theme:{theme}", theme, Path(theme, *parts[2:])
    if head == "tasks" or (len(parts) == 1 and relative.name.casefold() == "tasks.json"):
        return (
            "rule",
            None,
            Path("common", "tasks", *parts[1:] if head == "tasks" else [relative.name]),
        )
    if head in {"template", "templates"}:
        return "template", None, Path("common", "templates", *parts[1:])
    if any(token in head for token in ("paddle", "ocr", "onnx", "recognition")):
        return "ocr", None, Path("common", "ocr", *parts)
    if head in {"arknights-tile-pos", "map", "maps", "tile", "tiles"}:
        return "map", None, Path("common", "map", *parts[1:])
    return None


def pack_directory(output: Path, region: str = "unknown", game_version: str = "unknown") -> Path:
    return (
        output
        / "packs"
        / _safe_component(region, "unknown")
        / _safe_component(game_version, "unknown")
    )


def import_maa_resource(
    source: Path,
    output: Path,
    *,
    region: str = "unknown",
    game_version: str = "unknown",
    license_name: str = "",
    commit: str = "",
) -> dict:
    resource_root = _source_root(Path(source))
    output = Path(output)
    target_root = pack_directory(output, region, game_version)
    target_root.mkdir(parents=True, exist_ok=True)

    collected: list[tuple[Path, Path, str, str | None, str]] = []
    target_paths: set[str] = set()
    skipped: list[str] = []
    total_size = 0
    output_resolved = target_root.resolve()
    for current, dirs, names in os.walk(resource_root, followlinks=False):
        dirs[:] = sorted(name for name in dirs if name.casefold() not in {".git", "cache"})
        current_path = Path(current)
        for name in sorted(names):
            path = current_path / name
            if path.is_symlink():
                skipped.append(path.relative_to(resource_root).as_posix())
                continue
            if not path.is_file() or not _contained(path, resource_root):
                skipped.append(path.relative_to(resource_root).as_posix())
                continue
            if _contained(path, output_resolved):
                continue
            relative = path.relative_to(resource_root)
            classified = _classify(relative, resource_root)
            if classified is None:
                skipped.append(relative.as_posix())
                continue
            category, theme, target_relative = classified
            target_key = target_relative.as_posix()
            if target_key in target_paths:
                skipped.append(relative.as_posix())
                continue
            size = path.stat().st_size
            if size > MAX_FILE_BYTES or total_size + size > MAX_TOTAL_BYTES:
                skipped.append(relative.as_posix())
                continue
            total_size += size
            target_paths.add(target_key)
            collected.append((path, target_relative, category, theme, relative.as_posix()))

    if not collected:
        raise ValueError("no supported MAA assets found")

    files: list[AssetFile] = []
    themes: set[str] = set()
    for source_path, target_relative, category, theme, _ in collected:
        target = target_root / target_relative
        if not _contained(target, target_root):
            skipped.append(source_path.as_posix())
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if source_path.suffix.casefold() == ".json":
            try:
                content = _normalize_json(source_path)
            except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
                skipped.append(source_path.relative_to(resource_root).as_posix())
                continue
            target.write_bytes(content)
        else:
            shutil.copyfile(source_path, target)
        digest, size = _sha256(target)
        files.append(
            AssetFile(
                path=target_relative.as_posix(),
                sha256=digest,
                size=size,
                category=category,
                theme=theme,
            )
        )
        if theme:
            themes.add(theme)

    files.sort(key=lambda item: item.path)
    integrity = hashlib.sha256()
    for item in files:
        integrity.update(f"{item.path}\0{item.sha256}\n".encode("utf-8"))
    safe_region = _safe_component(region, "unknown")
    safe_version = _safe_component(game_version, "unknown")
    manifest = PackManifest(
        pack_id=f"{safe_region}-{safe_version}",
        source=str(resource_root.resolve()),
        source_commit=commit,
        license=license_name or "unverified",
        redistribution="verified" if license_name.strip() else "unverified",
        region=region or "unknown",
        game_version=game_version or "unknown",
        themes=sorted(themes),
        files=files,
        skipped=sorted(set(skipped)),
        content_hash=integrity.hexdigest(),
    )
    manifest_path = target_root / "manifest.json"
    manifest_path.write_text(manifest.model_dump_json(indent=2) + "\n", encoding="utf-8")
    result = manifest.model_dump(mode="json")
    result["pack_dir"] = str(target_root)
    result["manifest_path"] = str(manifest_path)
    return result


def load_pack(path: Path, *, verify: bool = True) -> PackManifest:
    path = Path(path)
    if path.is_dir():
        manifest_path = path / "manifest.json"
        pack_root = path
    else:
        manifest_path = path
        pack_root = path.parent
    if not manifest_path.is_file():
        raise ValueError("asset pack manifest not found")
    manifest = PackManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    if not verify:
        return manifest
    for item in manifest.files:
        relative = Path(item.path)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError("unsafe asset path in manifest")
        target = pack_root / relative
        if not _contained(target, pack_root) or not target.is_file():
            raise ValueError(f"asset file missing: {item.path}")
        digest, size = _sha256(target)
        if digest != item.sha256 or size != item.size:
            raise ValueError(f"asset checksum mismatch: {item.path}")
    integrity = hashlib.sha256()
    for item in sorted(manifest.files, key=lambda entry: entry.path):
        integrity.update(f"{item.path}\0{item.sha256}\n".encode("utf-8"))
    if integrity.hexdigest() != manifest.content_hash:
        raise ValueError("asset pack content hash mismatch")
    return manifest


def find_pack(
    asset_dir: Path,
    theme: str | None = None,
    *,
    region: str | None = None,
    game_version: str | None = None,
) -> tuple[Path, PackManifest] | None:
    root = Path(asset_dir) / "packs"
    if not root.is_dir():
        return None
    candidates: list[tuple[Path, PackManifest]] = []
    for manifest_path in root.glob("*/*/manifest.json"):
        try:
            manifest = load_pack(manifest_path, verify=False)
        except (ValueError, OSError):
            continue
        if region and manifest.region != region:
            continue
        if game_version and manifest.game_version != game_version:
            continue
        if theme and theme not in manifest.themes:
            continue
        candidates.append((manifest_path.parent, manifest))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[1].created_at, item[1].pack_id), reverse=True)
    return candidates[0]
