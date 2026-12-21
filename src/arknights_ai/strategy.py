from enum import StrEnum
from typing import Literal

from pydantic import Field

from .knowledge import Rule, ThemePack
from .state import Contract, DecisionKind, GameState, Id, Probability


class Status(StrEnum):
    RECOMMENDED = "RECOMMENDED"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    MODEL_UNAVAILABLE = "MODEL_UNAVAILABLE"
    INVALID_CANDIDATES = "INVALID_CANDIDATES"


class Candidate(Contract):
    candidate_id: Id
    option_instance_id: Id
    target_id: Id
    label: str
    description: str
    resource_delta: dict[str, int]
    rule_evidence_ids: list[Id]
    baseline_priority: int


class CandidateSet(Contract):
    snapshot_id: Id
    decision_kind: DecisionKind
    candidates: list[Candidate] = Field(default_factory=list)
    excluded: dict[Id, list[str]] = Field(default_factory=dict)
    missing: list[str] = Field(default_factory=list)
    supporting_notes: list[str] = Field(default_factory=list)


class Recommendation(Contract):
    decision_id: Id
    snapshot_id: Id
    status: Status
    preferred_candidate_id: Id | None = None
    alternatives: list[Id] = Field(default_factory=list)
    baseline_candidate_id: Id | None = None
    reasons: list[str] = Field(default_factory=list)
    evidence_refs: list[Id] = Field(default_factory=list)
    policy_version: str = "1"
    calibration_version: Id | None = None
    pack_version: Id
    ruleset_version: Id


class Calibration(Contract):
    calibration_version: Id
    model_id: Id
    theme_id: Id
    pack_version: Id
    ruleset_version: Id
    decision_kind: DecisionKind
    minimum_top_probability: Probability
    region: Id | None = None
    game_version: Id | None = None
    difficulty_id: Id | None = None
    policy_version: Id | None = None
    provider: Literal["opencode", "typesafe"] | None = None


def _check_rule(rule: Rule, state: GameState) -> tuple[list[str], list[str]]:
    missing, excluded = [], []
    fields = state.fields
    if rule.from_nodes:
        node = fields.current_node.confirmed()
        if node is None:
            missing.append("current_node")
        elif node not in rule.from_nodes:
            excluded.append("node_not_connected")
    if rule.difficulties and state.game_context.difficulty_id not in rule.difficulties:
        excluded.append("difficulty_restricted")
    if rule.voucher_id is not None:
        vouchers = fields.vouchers.confirmed()
        if vouchers is None:
            missing.append("vouchers")
        elif rule.voucher_id not in vouchers:
            excluded.append("voucher_missing")
    for name, cost in (("hope", rule.hope_cost), ("ingots", rule.ingot_cost)):
        if cost:
            available = getattr(fields, name).confirmed()
            if available is None:
                missing.append(name)
            elif cost > available:
                excluded.append(f"insufficient_{name}")
    if rule.requires_squad_space:
        squad, capacity = fields.squad.confirmed(), fields.squad_capacity.confirmed()
        if squad is None or capacity is None:
            missing.append("squad_or_capacity")
        elif len(squad) >= capacity:
            excluded.append("squad_full")
    return missing, excluded


def generate_candidates(state: GameState, pack: ThemePack) -> CandidateSet:
    result = CandidateSet(snapshot_id=state.snapshot_id, decision_kind=state.decision_kind)
    if not pack.matches(state.game_context):
        result.missing.append("compatible_theme_pack")
        return result
    if state.decision_kind in (DecisionKind.EVENT, DecisionKind.STAGE):
        evidence = (
            state.fields.events
            if state.decision_kind == DecisionKind.EVENT
            else state.fields.stages
        )
        for entry_id in evidence.confirmed() or []:
            entry = pack.entries.get(entry_id)
            if entry is not None and entry.kind == state.decision_kind.value:
                result.supporting_notes.append(f"{entry.label}: {entry.description}")
        result.missing.append("no_ranking_rules_for_scenario")
        return result
    if pack.completeness.get(state.decision_kind) not in ("synthetic", "verified"):
        result.missing.append("verified_rule_coverage")
        return result
    options = state.fields.options.confirmed()
    if options is None:
        result.missing.append("observed_options")
        return result
    rules = {rule.target_id: rule for rule in pack.rules if rule.kind == state.decision_kind}
    for option in options:
        rule = rules.get(option.target_id)
        if rule is None:
            result.missing.append(f"verified_rule:{option.target_id}")
            continue
        missing, excluded = _check_rule(rule, state)
        if excluded:
            result.excluded[option.instance_id] = excluded
        elif missing:
            result.missing.extend(missing)
        else:
            entry = pack.entries[option.target_id]
            result.candidates.append(
                Candidate(
                    candidate_id=option.instance_id,
                    option_instance_id=option.instance_id,
                    target_id=option.target_id,
                    label=entry.label,
                    description=entry.description,
                    resource_delta={"hope": -rule.hope_cost, "ingots": -rule.ingot_cost},
                    rule_evidence_ids=[rule.rule_id, *rule.source_ids, *entry.source_ids],
                    baseline_priority=rule.baseline_priority,
                )
            )
    result.missing = sorted(set(result.missing))
    return result


def recommend(
    decision_id,
    state,
    candidates,
    model=None,
    error=None,
    calibration: Calibration | None = None,
    *,
    provider: str | None = None,
) -> Recommendation:
    baseline = sorted(candidates.candidates, key=lambda c: (-c.baseline_priority, c.candidate_id))
    recommendation = Recommendation(
        decision_id=decision_id,
        snapshot_id=state.snapshot_id,
        status=Status.INSUFFICIENT_DATA,
        pack_version=state.game_context.pack_version,
        ruleset_version=state.game_context.ruleset_version,
        baseline_candidate_id=baseline[0].candidate_id if baseline else None,
    )
    if candidates.missing:
        recommendation.reasons = candidates.missing + candidates.supporting_notes
    elif not baseline:
        recommendation.status = Status.INVALID_CANDIDATES
        recommendation.reasons = ["no_legal_candidate"]
    elif len(baseline) == 1:
        recommendation.status = Status.RECOMMENDED
        recommendation.preferred_candidate_id = baseline[0].candidate_id
        recommendation.evidence_refs = baseline[0].rule_evidence_ids
        recommendation.reasons = ["only_legal_candidate"]
    elif error or model is None:
        recommendation.status = Status.MODEL_UNAVAILABLE
        recommendation.alternatives = [candidate.candidate_id for candidate in baseline]
        recommendation.reasons = [error or "model_not_run"]
    else:
        answers = model.answers
        probabilities = answers["pick"].probabilities
        ranked = sorted(
            baseline,
            key=lambda c: (-probabilities[c.candidate_id], -c.baseline_priority, c.candidate_id),
        )
        first, second = ranked[:2]
        recommendation.status = Status.NEEDS_REVIEW
        recommendation.preferred_candidate_id = first.candidate_id
        recommendation.alternatives = [candidate.candidate_id for candidate in ranked[1:]]
        recommendation.evidence_refs = first.rule_evidence_ids
        reasons = ["ranked_by_choice"]
        first_id, second_id = first.candidate_id, second.candidate_id
        conflict = (
            answers[f"fit:{first_id}"].score < answers[f"fit:{second_id}"].score
            or answers[f"risk:{first_id}"].score > answers[f"risk:{second_id}"].score
            or answers[f"pressure:{first_id}"].score > answers[f"pressure:{second_id}"].score
        )
        if conflict:
            reasons.append("model_signals_conflict")
        if probabilities[first_id] == probabilities[second_id]:
            reasons.append("tied_choice_probability")
        if calibration is not None and (
            provider is not None
            and calibration.provider == provider
            and calibration.model_id == model.model
            and calibration.theme_id == state.game_context.theme_id
            and calibration.region == state.game_context.region
            and calibration.game_version == state.game_context.game_version
            and calibration.difficulty_id == state.game_context.difficulty_id
            and calibration.policy_version == recommendation.policy_version
            and calibration.pack_version == state.game_context.pack_version
            and calibration.ruleset_version == state.game_context.ruleset_version
            and calibration.decision_kind == state.decision_kind
        ):
            recommendation.calibration_version = calibration.calibration_version
            if (
                not conflict
                and probabilities[first_id] > probabilities[second_id]
                and probabilities[first_id] >= calibration.minimum_top_probability
            ):
                recommendation.status = Status.RECOMMENDED
            elif probabilities[first_id] < calibration.minimum_top_probability:
                reasons.append("below_calibrated_probability")
        else:
            reasons.append("calibration_not_available")
        recommendation.reasons = reasons
    return recommendation
