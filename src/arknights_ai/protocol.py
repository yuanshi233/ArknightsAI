from __future__ import annotations

import json
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import uuid4

from pydantic import Field, field_validator, model_validator

from .config import Contract

PROTOCOL_VERSION = 1
MAX_FRAME_BYTES = 2 * 1024 * 1024


class ScreenKind(StrEnum):
    UNKNOWN = "unknown"
    TITLE = "title"
    MAIN_MENU = "main_menu"
    ROGUELIKE_HOME = "roguelike_home"
    THEME_SELECT = "theme_select"
    DIFFICULTY = "difficulty"
    SQUAD = "squad"
    ROLES = "roles"
    OPENING_RECRUIT = "opening_recruit"
    OPERATOR_SELECT = "operator_select"
    CONFIRM = "confirm"
    ANIMATION = "animation"
    MAP = "map"
    BATTLE = "battle"
    BATTLE_RESULT = "battle_result"
    RECRUIT = "recruit"
    SHOP = "shop"
    ENCOUNTER = "encounter"
    REWARD = "reward"
    COLLECTIBLE = "collectible"
    LEVEL_UP = "level_up"
    SETTLEMENT = "settlement"
    ERROR = "error"


class ElementKind(StrEnum):
    BUTTON = "button"
    OPTION = "option"
    NODE = "node"
    OPERATOR = "operator"
    TILE = "tile"
    ITEM = "item"
    ENEMY = "enemy"
    TEXT = "text"
    OTHER = "other"


class ActionKind(StrEnum):
    CLICK = "click"
    CHOOSE = "choose"
    SELECT_NODE = "select_node"
    RECRUIT = "recruit"
    SHOP_BUY = "shop_buy"
    SHOP_LEAVE = "shop_leave"
    EVENT_CHOICE = "event_choice"
    DEPLOY = "deploy"
    SKILL = "skill"
    RETREAT = "retreat"
    SPEED = "speed"
    PAUSE = "pause"
    RESUME = "resume"
    WAIT = "wait"
    RESTART = "restart"
    EXIT_RUN = "exit_run"
    STOP = "stop"
    NOOP = "noop"


class FrameType(StrEnum):
    CONFIG = "config"
    OBSERVATION = "observation"
    ACTION = "action"
    ACTION_RESULT = "action_result"
    RUN_COMPLETE = "run_complete"
    COMPLETE = "complete"
    STOP = "stop"
    ERROR = "error"


class Outcome(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    STOPPED = "stopped"
    ERROR = "error"
    RUNNING = "running"


class Bounds(Contract):
    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)
    width: float = Field(gt=0.0, le=1.0)
    height: float = Field(gt=0.0, le=1.0)

    @model_validator(mode="after")
    def inside_frame(self):
        if self.x + self.width > 1.000_001 or self.y + self.height > 1.000_001:
            raise ValueError("element bounds exceed the normalized frame")
        return self


class WindowInfo(Contract):
    title: str = "明日方舟"
    width: int = Field(ge=1, le=10_000)
    height: int = Field(ge=1, le=10_000)
    dpi_scale: float = Field(default=1.0, gt=0.0, le=8.0)
    foreground: bool = False


class Element(Contract):
    id: str = Field(min_length=1, max_length=160)
    kind: ElementKind
    label: str = Field(default="", max_length=300)
    bounds: Bounds
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    enabled: bool = True
    data: dict[str, Any] = Field(default_factory=dict)


class Resources(Contract):
    floor: int | None = Field(default=None, ge=0, le=999)
    life: int | None = Field(default=None, ge=0, le=9999)
    max_life: int | None = Field(default=None, ge=0, le=9999)
    hope: int | None = Field(default=None, ge=0, le=9999)
    ingots: int | None = Field(default=None, ge=0, le=99_999)
    values: dict[str, int] = Field(default_factory=dict)


class BattleOperator(Contract):
    id: str = Field(min_length=1, max_length=160)
    name: str = Field(min_length=1, max_length=100)
    tile_id: str | None = None
    elite: int = Field(default=0, ge=0, le=2)
    level: int = Field(default=0, ge=0, le=100)
    available: bool = True
    cooldown_seconds: float | None = Field(default=None, ge=0.0, le=999.0)
    skill_ready: bool = False
    retreat_available: bool = True
    element_id: str | None = None


class BattleTile(Contract):
    id: str = Field(min_length=1, max_length=160)
    row: int = Field(ge=0, le=64)
    col: int = Field(ge=0, le=64)
    kind: Literal["melee", "ranged", "all", "forbidden", "unknown"] = "unknown"
    occupied_by: str | None = None
    reachable: bool = True
    element_id: str | None = None


class BattleState(Contract):
    active: bool = True
    paused: bool = False
    speed: int = Field(default=1, ge=1, le=4)
    dp: int | None = Field(default=None, ge=0, le=999)
    max_dp: int | None = Field(default=None, ge=0, le=999)
    enemies_total: int | None = Field(default=None, ge=0, le=999)
    enemies_defeated: int | None = Field(default=None, ge=0, le=999)
    enemies_remaining: int | None = Field(default=None, ge=0, le=999)
    operators: list[BattleOperator] = Field(default_factory=list)
    tiles: list[BattleTile] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique_ids(self):
        operator_ids = [operator.id for operator in self.operators]
        tile_ids = [tile.id for tile in self.tiles]
        if len(operator_ids) != len(set(operator_ids)):
            raise ValueError("battle operator IDs must be unique")
        if len(tile_ids) != len(set(tile_ids)):
            raise ValueError("battle tile IDs must be unique")
        return self


class Observation(Contract):
    run_id: str = Field(min_length=1, max_length=120)
    seq: int = Field(ge=0)
    captured_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    window: WindowInfo
    screen: ScreenKind = ScreenKind.UNKNOWN
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    theme_hint: str | None = None
    elements: list[Element] = Field(default_factory=list)
    resources: Resources = Field(default_factory=Resources)
    battle: BattleState | None = None
    evidence: list[str] = Field(default_factory=list, max_length=200)
    unknown_fields: list[str] = Field(default_factory=list, max_length=100)
    frame_hash: str = Field(default="", max_length=128)
    notes: list[str] = Field(default_factory=list, max_length=100)

    @field_validator("captured_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.utcoffset() is None:
            raise ValueError("captured_at requires a timezone")
        return value

    @model_validator(mode="after")
    def unique_elements(self):
        element_ids = [element.id for element in self.elements]
        if len(element_ids) != len(set(element_ids)):
            raise ValueError("element IDs must be unique")
        return self


class InputStep(Contract):
    op: Literal["click", "swipe", "key", "wait"]
    element_id: str | None = None
    x: float | None = Field(default=None, ge=0.0, le=1.0)
    y: float | None = Field(default=None, ge=0.0, le=1.0)
    to_x: float | None = Field(default=None, ge=0.0, le=1.0)
    to_y: float | None = Field(default=None, ge=0.0, le=1.0)
    duration_ms: int = Field(default=0, ge=0, le=60_000)
    key: str | None = Field(default=None, max_length=32)

    @model_validator(mode="after")
    def validate_step(self):
        if self.op == "click":
            if self.element_id is None and (self.x is None or self.y is None):
                raise ValueError("click requires element_id or normalized coordinates")
        elif self.op == "swipe":
            if None in (self.x, self.y, self.to_x, self.to_y):
                raise ValueError("swipe requires start and end coordinates")
        elif self.op == "key":
            if not self.key:
                raise ValueError("key step requires a key name")
        elif self.duration_ms <= 0:
            raise ValueError("wait step requires duration_ms")
        return self


class Action(Contract):
    action_id: str = Field(default_factory=lambda: uuid4().hex)
    observation_seq: int = Field(ge=0)
    kind: ActionKind
    steps: list[InputStep] = Field(default_factory=list, max_length=20)
    expected_screen: ScreenKind | None = None
    source: Literal["local", "jev"] = "local"
    reason: str = Field(default="", max_length=1000)
    decision_ref: str | None = Field(default=None, max_length=160)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_steps(self):
        if self.kind in {ActionKind.STOP, ActionKind.NOOP} and self.steps:
            raise ValueError("stop or no-op actions cannot contain input steps")
        if self.kind not in {ActionKind.STOP, ActionKind.NOOP} and not self.steps:
            raise ValueError("input actions require at least one step")
        return self


class ActionResult(Contract):
    action_id: str = Field(min_length=1, max_length=160)
    success: bool
    executed_steps: int = Field(default=0, ge=0, le=100)
    error: str | None = Field(default=None, max_length=1000)
    at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class RunComplete(Contract):
    run_id: str = Field(min_length=1, max_length=120)
    outcome: Outcome
    message: str = Field(default="", max_length=1000)
    completed_runs: int = Field(default=0, ge=0)
    remaining_runs: int = Field(default=0, ge=0)
    summary: dict[str, Any] = Field(default_factory=dict)


class ErrorInfo(Contract):
    code: str = Field(min_length=1, max_length=120)
    message: str = Field(min_length=1, max_length=2000)
    retryable: bool = False


class Frame(Contract):
    protocol_version: Literal[1] = PROTOCOL_VERSION
    id: str = Field(default_factory=lambda: uuid4().hex)
    type: FrameType
    payload: dict[str, Any]


def make_frame(frame_type: FrameType, payload: Contract | dict[str, Any]) -> Frame:
    data = payload.model_dump(mode="json") if isinstance(payload, Contract) else payload
    return Frame(type=frame_type, payload=data)


def encode_frame(frame: Frame) -> bytes:
    data = json.dumps(frame.model_dump(mode="json"), ensure_ascii=False, separators=(",", ":"))
    raw = data.encode("utf-8")
    if len(raw) + 1 > MAX_FRAME_BYTES:
        raise ValueError("protocol frame exceeds size limit")
    return raw + b"\n"


def decode_frame(line: str | bytes) -> Frame:
    raw = line.encode("utf-8") if isinstance(line, str) else line
    if len(raw) > MAX_FRAME_BYTES:
        raise ValueError("protocol frame exceeds size limit")
    return Frame.model_validate_json(raw)


def payload_frame(frame: Frame, expected: FrameType, model):
    if frame.type != expected:
        raise ValueError(f"expected {expected.value} frame, got {frame.type.value}")
    return model.model_validate(frame.payload)
