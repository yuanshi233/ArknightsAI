from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, model_validator

Id = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}$")]
Count = Annotated[int, Field(strict=True, ge=0)]
Probability = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
T = TypeVar("T")


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Provenance(StrEnum):
    OBSERVED = "observed"
    DERIVED = "derived"
    INFERRED = "inferred"
    UNKNOWN = "unknown"


class Evidence(Contract, Generic[T]):
    value: T | None = None
    provenance: Provenance = Provenance.UNKNOWN
    evidence_ref: Id | None = None
    recognition_confidence: Probability | None = None

    @model_validator(mode="after")
    def validate_evidence(self):
        if self.provenance == Provenance.UNKNOWN:
            if self.value is not None or self.evidence_ref is not None:
                raise ValueError("unknown evidence cannot contain a value or reference")
        elif self.value is None or self.evidence_ref is None:
            raise ValueError("known evidence requires a value and an evidence reference")
        return self

    def confirmed(self) -> T | None:
        if self.provenance in (Provenance.OBSERVED, Provenance.DERIVED):
            return self.value
        return None


class DecisionKind(StrEnum):
    ROUTE = "route"
    RECRUIT = "recruit"
    COLLECTIBLE = "collectible"
    EVENT = "event"
    STAGE = "stage"


class GameContext(Contract):
    theme_id: Id
    region: Id
    game_version: Id
    difficulty_id: Id
    pack_version: Id
    ruleset_version: Id


class VisibleOption(Contract):
    instance_id: Id
    target_id: Id


class StateFields(Contract):
    floor: Evidence[Count] = Field(default_factory=Evidence[Count])
    life: Evidence[Count] = Field(default_factory=Evidence[Count])
    life_limit: Evidence[Count] = Field(default_factory=Evidence[Count])
    hope: Evidence[Count] = Field(default_factory=Evidence[Count])
    ingots: Evidence[Count] = Field(default_factory=Evidence[Count])
    squad: Evidence[list[Id]] = Field(default_factory=Evidence[list[Id]])
    squad_capacity: Evidence[Count] = Field(default_factory=Evidence[Count])
    deployment_limit: Evidence[Count] = Field(default_factory=Evidence[Count])
    vouchers: Evidence[list[Id]] = Field(default_factory=Evidence[list[Id]])
    collectibles: Evidence[list[Id]] = Field(default_factory=Evidence[list[Id]])
    current_node: Evidence[Id] = Field(default_factory=Evidence[Id])
    route_history: Evidence[list[Id]] = Field(default_factory=Evidence[list[Id]])
    options: Evidence[list[VisibleOption]] = Field(default_factory=Evidence[list[VisibleOption]])
    events: Evidence[list[Id]] = Field(default_factory=Evidence[list[Id]])
    stages: Evidence[list[Id]] = Field(default_factory=Evidence[list[Id]])

    @model_validator(mode="after")
    def validate_fields(self):
        life, cap = self.life.confirmed(), self.life_limit.confirmed()
        if life is not None and cap is not None and life > cap:
            raise ValueError("life exceeds its limit")
        options = self.options.value or []
        if len({option.instance_id for option in options}) != len(options):
            raise ValueError("option instance IDs must be unique")
        return self


class GameState(Contract):
    schema_version: Literal[1]
    snapshot_id: Id
    run_id: Id
    captured_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    game_context: GameContext
    decision_kind: DecisionKind
    fields: StateFields

    @model_validator(mode="after")
    def validate_time(self):
        if self.captured_at.utcoffset() is None:
            raise ValueError("captured_at requires a timezone")
        self.captured_at = self.captured_at.astimezone(UTC)
        return self
