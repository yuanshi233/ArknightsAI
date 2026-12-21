from datetime import UTC, datetime
from uuid import uuid4

from .knowledge import ThemePack
from .recorder import Recorder
from .state import GameState


def record_demo(recorder: Recorder, theme: str = "sample.alpha") -> dict:
    from .application import ChoiceRecord, Observation, analyze, record_choice, record_observation

    run_id = f"sample.{uuid4().hex}"
    pack = synthetic_pack(theme)
    for kind in ("route", "recruit", "collectible"):
        result = analyze(recorder, synthetic_state(kind, run_id, theme), pack)
        candidate_id = result.recommendation.preferred_candidate_id
        if candidate_id is None:
            raise ValueError("synthetic demo did not produce a candidate")
        record_choice(
            recorder,
            ChoiceRecord(decision_id=result.recommendation.decision_id, candidate_id=candidate_id),
        )
    record_observation(
        recorder, Observation(run_id=run_id, result="synthetic demo ended"), final=True
    )
    return recorder.export(run_id)


def synthetic_pack(theme: str = "sample.alpha") -> ThemePack:
    entries = {
        "sample.start": ("node", "示例起点", "当前位置", []),
        "sample.route.a": ("node", "示例休整", "获得休整机会", []),
        "sample.route.b": ("node", "示例挑战", "挑战当前队伍的对空能力", []),
        "sample.voucher": ("voucher", "示例招募券", "示例招募凭证", []),
        "sample.operator.a": ("operator", "示例守卫", "承担前线伤害", ["frontline"]),
        "sample.operator.b": ("operator", "示例射手", "可应对空中单位", ["anti_air"]),
        "sample.item.a": ("collectible", "示例防护", "改善队伍生存能力", []),
        "sample.item.b": ("collectible", "示例补给", "有利于持续作战", []),
    }
    rules = [
        {"kind": "route", "target_id": "sample.route.a", "from_nodes": ["sample.start"]},
        {"kind": "route", "target_id": "sample.route.b", "from_nodes": ["sample.start"]},
        {
            "kind": "recruit",
            "target_id": "sample.operator.a",
            "voucher_id": "sample.voucher",
            "hope_cost": 2 if theme == "sample.alpha" else 5,
            "requires_squad_space": True,
        },
        {
            "kind": "recruit",
            "target_id": "sample.operator.b",
            "voucher_id": "sample.voucher",
            "hope_cost": 3,
            "requires_squad_space": True,
        },
        {"kind": "collectible", "target_id": "sample.item.a", "ingot_cost": 1},
        {"kind": "collectible", "target_id": "sample.item.b", "ingot_cost": 0},
    ]
    return ThemePack.model_validate(
        {
            "schema_version": 1,
            "theme_id": theme,
            "region": "synthetic",
            "game_version": "sample.1",
            "data_version": "1",
            "ruleset_version": "1",
            "last_verified_at": "2026-12-21T00:00:00Z",
            "completeness": {kind: "synthetic" for kind in ("route", "recruit", "collectible")},
            "sources": [
                {
                    "source_id": "sample.source",
                    "reference": "Project synthetic fixture",
                    "redistribution": "project_owned",
                }
            ],
            "difficulties": ["sample.normal"],
            "entries": {
                key: {
                    "kind": kind,
                    "label": label,
                    "description": description,
                    "roles": roles,
                    "source_ids": ["sample.source"],
                }
                for key, (kind, label, description, roles) in entries.items()
            },
            "rules": [
                {
                    **rule,
                    "rule_id": f"sample.rule.{index}",
                    "source_ids": ["sample.source"],
                    "baseline_priority": index % 2,
                }
                for index, rule in enumerate(rules)
            ],
        }
    )


def synthetic_state(kind: str, run_id: str, theme: str = "sample.alpha") -> GameState:
    target = {"route": "route", "recruit": "operator", "collectible": "item"}[kind]
    field_values = {
        "floor": 2,
        "life": 5,
        "life_limit": 7,
        "hope": 4,
        "ingots": 3,
        "current_node": "sample.start",
        "squad": [],
        "squad_capacity": 2,
        "vouchers": ["sample.voucher"],
        "collectibles": [],
        "options": [
            {"instance_id": f"sample.{kind}.{suffix}", "target_id": f"sample.{target}.{suffix}"}
            for suffix in ("a", "b")
        ],
    }
    return GameState.model_validate(
        {
            "schema_version": 1,
            "snapshot_id": f"{run_id}.{kind}",
            "run_id": run_id,
            "captured_at": datetime.now(UTC),
            "game_context": {
                "theme_id": theme,
                "region": "synthetic",
                "game_version": "sample.1",
                "difficulty_id": "sample.normal",
                "pack_version": "1",
                "ruleset_version": "1",
            },
            "decision_kind": kind,
            "fields": {
                name: {"value": value, "provenance": "observed", "evidence_ref": "sample.manual"}
                for name, value in field_values.items()
            },
        }
    )
