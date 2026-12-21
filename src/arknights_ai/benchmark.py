from collections import defaultdict
from dataclasses import dataclass
from random import Random
from typing import Literal

from pydantic import Field, model_validator

from .application import Analysis
from .jev import ChoiceAnswer
from .recorder import Recorder
from .state import Contract, Id


class Label(Contract):
    run_id: Id
    decision_id: Id
    split: Literal["development", "calibration", "test"]
    legal_candidate_ids: set[Id]
    acceptable_candidate_ids: set[Id]

    @model_validator(mode="after")
    def validate_choices(self):
        if not self.acceptable_candidate_ids <= self.legal_candidate_ids:
            raise ValueError("acceptable choices must be explicitly labeled legal")
        if self.legal_candidate_ids and not self.acceptable_candidate_ids:
            raise ValueError("label at least one acceptable choice when legal choices exist")
        return self


class Dataset(Contract):
    schema_version: Literal[1]
    dataset_id: Id
    labels: list[Label] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_splits(self):
        splits, decisions = {}, set()
        for label in self.labels:
            if splits.setdefault(label.run_id, label.split) != label.split:
                raise ValueError("the same run cannot appear in different splits")
            if label.decision_id in decisions:
                raise ValueError("the same decision cannot be labeled twice")
            decisions.add(label.decision_id)
        return self


@dataclass(frozen=True)
class Case:
    label: Label
    generated: set[str]
    preferred_ok: bool
    baseline_ok: bool
    probability: float | None
    eligible: bool
    has_recommendation: bool


def _ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def _paired_interval(cases: list[Case]) -> list[float] | None:
    counts: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for case in cases:
        run = counts[case.label.run_id]
        run[0] += case.preferred_ok - case.baseline_ok
        run[1] += 1
    if len(counts) < 2:
        return None
    rng = Random(0)
    grouped = [counts[run_id] for run_id in sorted(counts)]
    draws = []
    for _ in range(1000):
        sample = rng.choices(grouped, k=len(grouped))
        draws.append(sum(row[0] for row in sample) / sum(row[1] for row in sample))
    draws.sort()
    return [draws[25], draws[974]]


def _reliability(cases: list[Case]) -> list[dict]:
    bins = defaultdict(list)
    for case in cases:
        bins[min(9, int(case.probability * 10))].append(case)
    return [
        {
            "lower": index / 10,
            "upper": (index + 1) / 10,
            "sample_count": len(group),
            "mean_probability": sum(case.probability for case in group) / len(group),
            "observed_agreement": sum(case.preferred_ok for case in group) / len(group),
        }
        for index, group in sorted(bins.items())
    ]


def _metrics(cases: list[Case], threshold: float | None) -> dict:
    model_cases = [case for case in cases if case.probability is not None]
    covered = [
        case
        for case in model_cases
        if threshold is not None and case.eligible and case.probability >= threshold
    ]
    recommended = [case for case in cases if case.has_recommendation]
    baseline = [case for case in cases if case.label.legal_candidate_ids]
    true_positive = sum(len(case.generated & case.label.legal_candidate_ids) for case in cases)
    return {
        "runs": len({case.label.run_id for case in cases}),
        "decisions": len(cases),
        "candidate_precision": _ratio(true_positive, sum(len(case.generated) for case in cases)),
        "candidate_recall": _ratio(
            true_positive, sum(len(case.label.legal_candidate_ids) for case in cases)
        ),
        "preferred_agreement": _ratio(
            sum(case.preferred_ok for case in recommended), len(recommended)
        ),
        "baseline_agreement": _ratio(sum(case.baseline_ok for case in baseline), len(baseline)),
        "ranked_decisions": len(model_cases),
        "reliability_bins": _reliability(model_cases),
        "top_choice_brier": sum((case.probability - case.preferred_ok) ** 2 for case in model_cases)
        / len(model_cases)
        if model_cases
        else None,
        "covered_decisions": len(covered),
        "coverage": _ratio(len(covered), len(cases)),
        "covered_model_agreement": _ratio(sum(case.preferred_ok for case in covered), len(covered)),
        "covered_baseline_agreement": _ratio(
            sum(case.baseline_ok for case in covered), len(covered)
        ),
        "covered_agreement_difference_ci95": _paired_interval(covered),
    }


def _select_threshold(cases: list[Case]) -> float | None:
    eligible = sorted((case for case in cases if case.eligible), key=lambda case: -case.probability)
    wins, threshold = 0, None
    for index, case in enumerate(eligible):
        wins += case.preferred_ok - case.baseline_ok
        end_of_tie = (
            index + 1 == len(eligible) or eligible[index + 1].probability != case.probability
        )
        if end_of_tie and wins >= 0:
            threshold = case.probability
    return threshold


def evaluate_dataset(recorder: Recorder, dataset: Dataset) -> dict:
    groups = defaultdict(lambda: defaultdict(list))
    snapshots = set()
    for label in dataset.labels:
        event = recorder.read_event("analysis", label.decision_id)
        analysis = Analysis.model_validate(event["payload"])
        rec = analysis.recommendation
        state = recorder.load_snapshot(rec.snapshot_id)
        if state.run_id != label.run_id or rec.snapshot_id in snapshots:
            raise ValueError("labels must point to distinct snapshots in their recorded runs")
        snapshots.add(rec.snapshot_id)
        model = analysis.model_run
        response = model.response if model else None
        answer = response.answers.get("pick") if response is not None else None
        probability = (
            answer.probabilities.get(rec.preferred_candidate_id)
            if isinstance(answer, ChoiceAnswer)
            else None
        )
        eligible = probability is not None and not {
            "model_signals_conflict",
            "tied_choice_probability",
        }.intersection(rec.reasons)
        context = state.game_context
        group = (
            context.theme_id,
            context.region,
            context.game_version,
            context.difficulty_id,
            context.pack_version,
            context.ruleset_version,
            state.decision_kind.value,
            rec.policy_version,
            model.provider if model else None,
            response.model if response else None,
        )
        groups[group][label.split].append(
            Case(
                label=label,
                generated={c.candidate_id for c in analysis.candidates.candidates},
                preferred_ok=rec.preferred_candidate_id in label.acceptable_candidate_ids,
                baseline_ok=rec.baseline_candidate_id in label.acceptable_candidate_ids,
                probability=probability,
                eligible=eligible,
                has_recommendation=rec.preferred_candidate_id is not None,
            )
        )
    report = []
    keys = (
        "theme",
        "region",
        "game_version",
        "difficulty",
        "pack_version",
        "ruleset_version",
        "decision_kind",
        "policy_version",
        "provider",
        "model",
    )
    for group, splits in groups.items():
        threshold = _select_threshold(splits["calibration"])
        test = _metrics(splits["test"], threshold)
        report.append(
            {
                "scope": dict(zip(keys, group, strict=True)),
                "candidate_threshold": threshold,
                "descriptive_only": group[1] == "synthetic" or group[8] in (None, "mock"),
                "splits": {
                    "development": _metrics(splits["development"], None),
                    "calibration": _metrics(splits["calibration"], threshold),
                    "test": test,
                },
            }
        )
    return {"schema_version": 1, "dataset_id": dataset.dataset_id, "groups": report}
