from __future__ import annotations

import json
from enum import StrEnum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Theme(StrEnum):
    PHANTOM = "Phantom"
    MIZUKI = "Mizuki"
    SAMI = "Sami"
    SARKAZ = "Sarkaz"
    JIEGARDEN = "JieGarden"


class OcrConfig(Contract):
    language: str = "chi_sim"
    tesseract_path: str | None = None
    model_dir: Path | None = None
    minimum_confidence: float = Field(default=0.55, ge=0.0, le=1.0)


class AppConfig(Contract):
    theme: Theme = Theme.PHANTOM
    mode: Literal["standard"] = "standard"
    squad: str = Field(default="后勤分队", min_length=1, max_length=32)
    roles: str = Field(default="稳扎稳打", min_length=1, max_length=32)
    core_char: str = Field(default="维什戴尔", min_length=0, max_length=64)
    difficulty: int = Field(default=0, ge=0, le=30)
    starts_count: int = Field(default=1, ge=1, le=100)
    model_id: str = Field(default="jev-1.13-free", min_length=1, max_length=120)
    endpoint: str = "https://opencode.ai/inference/systemone/v1/systemone"
    api_key_env: str = "JEV_API_KEY"
    ocr: OcrConfig = Field(default_factory=OcrConfig)
    canonical_width: int = Field(default=1280, ge=320, le=7680)
    canonical_height: int = Field(default=720, ge=180, le=4320)
    step_interval_ms: int = Field(default=500, ge=50, le=10_000)
    action_timeout_ms: int = Field(default=20_000, ge=500, le=120_000)
    model_timeout_ms: int = Field(default=20_000, ge=500, le=120_000)
    max_model_attempts: int = Field(default=2, ge=1, le=5)
    max_consecutive_failures: int = Field(default=2, ge=1, le=10)
    asset_dir: Path = Path("var/assets")
    asset_region: str = Field(default="", max_length=80)
    asset_game_version: str = Field(default="", max_length=80)
    log_dir: Path = Path("var/logs")
    capture_dir: Path | None = None
    dry_run: bool = False
    max_iterations: int | None = Field(default=None, ge=1, le=1_000_000)

    @field_validator("endpoint")
    @classmethod
    def validate_endpoint(cls, value: str) -> str:
        if not value.startswith(("https://", "http://127.0.0.1", "http://localhost")):
            raise ValueError("endpoint must use https or local http")
        return value


def load_config(path: Path | None = None, **overrides) -> AppConfig:
    data: dict = {}
    if path is not None:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("config must be a JSON object")
        data.update(raw)
    data.update({key: value for key, value in overrides.items() if value is not None})
    return AppConfig.model_validate(data)
