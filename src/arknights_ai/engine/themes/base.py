from __future__ import annotations

from abc import ABC, abstractmethod
from typing import ClassVar, Literal

from pydantic import Field, model_validator

from ...config import AppConfig, Contract, Theme
from ...protocol import Action, Observation, RunComplete


class Candidate(Contract):
    candidate_id: str = Field(min_length=1, max_length=120)
    label: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=1000)
    action: Action
    priority: int = 0
    tags: list[str] = Field(default_factory=list, max_length=20)


class DecisionPoint(Contract):
    decision_id: str = Field(min_length=1, max_length=160)
    observation_seq: int = Field(ge=0)
    kind: Literal["strategy", "battle"]
    instruction: str = Field(min_length=1, max_length=2000)
    candidates: list[Candidate] = Field(min_length=1, max_length=24)

    @model_validator(mode="after")
    def unique_candidates(self):
        candidate_ids = [candidate.candidate_id for candidate in self.candidates]
        if len(candidate_ids) != len(set(candidate_ids)):
            raise ValueError("candidate IDs must be unique")
        return self


class ThemeState(Contract):
    run_id: str = Field(min_length=1, max_length=120)
    theme: Theme
    config: AppConfig
    phase: str = Field(default="starting", min_length=1, max_length=80)
    completed_runs: int = Field(default=0, ge=0, le=1000)
    consecutive_failures: int = Field(default=0, ge=0, le=100)
    attempts_in_run: int = Field(default=0, ge=0, le=100)
    values: dict = Field(default_factory=dict)


class ThemeTurn(Contract):
    action: Action | None = None
    decision: DecisionPoint | None = None
    complete: RunComplete | None = None

    @model_validator(mode="after")
    def exactly_one_outcome(self):
        selected = sum(value is not None for value in (self.action, self.decision, self.complete))
        if selected != 1:
            raise ValueError("theme turn requires exactly one of action, decision, or complete")
        return self


class ThemePlugin(ABC):
    theme: ClassVar[Theme]
    display_name: ClassVar[str]

    def initial_state(self, run_id: str, config: AppConfig) -> ThemeState:
        return ThemeState(run_id=run_id, theme=self.theme, config=config)

    @abstractmethod
    def step(self, state: ThemeState, observation: Observation, config: AppConfig) -> ThemeTurn:
        raise NotImplementedError


_REGISTRY: dict[Theme, type[ThemePlugin]] = {}
_INSTANCES: dict[Theme, ThemePlugin] = {}


def register_theme(plugin: type[ThemePlugin]) -> type[ThemePlugin]:
    existing = _REGISTRY.get(plugin.theme)
    if existing is not None and existing is not plugin:
        raise ValueError(f"theme already registered: {plugin.theme.value}")
    _REGISTRY[plugin.theme] = plugin
    return plugin


def ensure_builtin_themes() -> None:
    from . import jie_garden, mizuki, phantom, sami, sarkaz

    _ = (phantom, mizuki, sami, sarkaz, jie_garden)


def get_theme_plugin(theme: Theme) -> ThemePlugin:
    ensure_builtin_themes()
    if theme not in _REGISTRY:
        raise KeyError(f"theme plugin not found: {theme.value}")
    if theme not in _INSTANCES:
        _INSTANCES[theme] = _REGISTRY[theme]()
    return _INSTANCES[theme]


def registered_themes() -> tuple[Theme, ...]:
    ensure_builtin_themes()
    return tuple(_REGISTRY)
