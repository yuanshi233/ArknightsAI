from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from .state import Contract, Count, DecisionKind, GameContext, Id


class Source(Contract):
    source_id: Id
    reference: str = Field(min_length=1, max_length=500)
    redistribution: Literal["project_owned", "permitted", "reference_only"]


class Entry(Contract):
    kind: Literal["operator", "voucher", "collectible", "event", "node", "stage", "enemy"]
    label: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=500)
    roles: list[Id] = Field(default_factory=list)
    source_ids: list[Id] = Field(min_length=1)


class Rule(Contract):
    rule_id: Id
    kind: Literal[DecisionKind.ROUTE, DecisionKind.RECRUIT, DecisionKind.COLLECTIBLE]
    target_id: Id
    source_ids: list[Id] = Field(min_length=1)
    from_nodes: list[Id] = Field(default_factory=list)
    voucher_id: Id | None = None
    hope_cost: Count = 0
    ingot_cost: Count = 0
    requires_squad_space: bool = False
    difficulties: list[Id] = Field(default_factory=list)
    baseline_priority: int = 0


class ThemePack(Contract):
    schema_version: Literal[1]
    theme_id: Id
    region: Id
    game_version: Id
    data_version: Id
    ruleset_version: Id
    last_verified_at: datetime
    completeness: dict[DecisionKind, Literal["synthetic", "partial", "verified"]]
    sources: list[Source] = Field(min_length=1)
    difficulties: list[Id] = Field(min_length=1)
    entries: dict[Id, Entry]
    rules: list[Rule]

    @model_validator(mode="after")
    def validate_references(self):
        sources = {source.source_id for source in self.sources}
        if len(sources) != len(self.sources) or self.last_verified_at.utcoffset() is None:
            raise ValueError("pack requires unique sources and a timezone-aware verification time")
        if ("synthetic" in self.completeness.values()) != (self.region == "synthetic"):
            raise ValueError("synthetic coverage requires a synthetic region")
        if self.region == "synthetic" and "verified" in self.completeness.values():
            raise ValueError("a synthetic pack cannot claim real coverage")
        seen = set()
        rule_ids = set()
        target_kinds = {"route": "node", "recruit": "operator", "collectible": "collectible"}
        for entry in self.entries.values():
            if not set(entry.source_ids) <= sources:
                raise ValueError("unknown entry source")
        for rule in self.rules:
            key = (rule.kind, rule.target_id)
            if key in seen or rule.rule_id in rule_ids:
                raise ValueError("duplicate rule ID or target")
            seen.add(key)
            rule_ids.add(rule.rule_id)
            self._check_entry(rule.target_id, target_kinds[rule.kind])
            for node in rule.from_nodes:
                self._check_entry(node, "node")
            if rule.kind == DecisionKind.ROUTE and not rule.from_nodes:
                raise ValueError("route rules require eligible origins")
            if rule.voucher_id is not None:
                self._check_entry(rule.voucher_id, "voucher")
            if not set(rule.source_ids) <= sources or not set(rule.difficulties) <= set(
                self.difficulties
            ):
                raise ValueError("unknown rule source or difficulty")
        return self

    def _check_entry(self, entity_id: Id, kind: str) -> None:
        entry = self.entries.get(entity_id)
        if entry is None or entry.kind != kind:
            raise ValueError(f"expected {kind} reference: {entity_id}")

    def matches(self, context: GameContext) -> bool:
        return (
            self.theme_id == context.theme_id
            and self.region == context.region
            and self.game_version == context.game_version
            and self.data_version == context.pack_version
            and self.ruleset_version == context.ruleset_version
            and context.difficulty_id in self.difficulties
        )


def read_json(path: Path, max_bytes: int = 2 * 1024 * 1024) -> bytes:
    with path.open("rb") as file:
        body = file.read(max_bytes + 1)
    if len(body) > max_bytes:
        raise ValueError("input file exceeds size limit")
    return body
