import json
import subprocess
import sys

import pytest
from pydantic import ValidationError

from arknights_ai.application import analyze
from arknights_ai.benchmark import Dataset
from arknights_ai.demo import synthetic_pack, synthetic_state
from arknights_ai.jev import Gateway, build_request
from arknights_ai.recorder import Recorder
from arknights_ai.strategy import Calibration, Status, generate_candidates, recommend


def test_benchmark_cli_scores_held_out_runs_without_retuning(tmp_path):
    db = tmp_path / "benchmark.sqlite3"
    recorder = Recorder(db)
    pack = synthetic_pack()
    labels = []
    for name, split, accepted in (
        ("train", "development", "b"),
        ("val", "calibration", "a"),
        ("test1", "test", "b"),
        ("test2", "test", "b"),
    ):
        run_id = f"sample.{name}"
        result = analyze(recorder, synthetic_state("recruit", run_id), pack)
        labels.append(
            {
                "run_id": run_id,
                "decision_id": result.recommendation.decision_id,
                "split": split,
                "legal_candidate_ids": ["sample.recruit.a", "sample.recruit.b"],
                "acceptable_candidate_ids": [f"sample.recruit.{accepted}"],
            }
        )
    dataset = {"schema_version": 1, "dataset_id": "sample.benchmark", "labels": labels}
    source = tmp_path / "labels.json"
    source.write_text(json.dumps(dataset), encoding="utf-8")
    output = subprocess.check_output(
        [
            sys.executable,
            "-m",
            "arknights_ai.cli",
            "--db",
            str(db),
            "benchmark",
            str(source),
        ]
    )
    (group,) = json.loads(output)["groups"]
    assert group["descriptive_only"] is True
    assert group["candidate_threshold"] == 0.7
    assert group["splits"]["calibration"]["covered_model_agreement"] == 1
    assert group["splits"]["development"]["covered_decisions"] == 0
    held_out = group["splits"]["test"]
    assert held_out["runs"] == 2
    assert held_out["candidate_precision"] == held_out["candidate_recall"] == 1
    assert held_out["covered_model_agreement"] == 0
    assert held_out["covered_baseline_agreement"] == 1
    assert held_out["covered_agreement_difference_ci95"] == [-1.0, -1.0]
    assert held_out["top_choice_brier"] == pytest.approx(0.49)
    assert held_out["reliability_bins"][0]["observed_agreement"] == 0


def test_calibration_applies_only_to_matching_scope():
    pack = synthetic_pack()
    state = synthetic_state("recruit", "sample.scope")
    candidates = generate_candidates(state, pack)
    response = (
        Gateway("mock").evaluate(build_request("jev-1.13-free", state, pack, candidates)).response
    )
    calibration = Calibration(
        **state.game_context.model_dump(),
        calibration_version="sample.calibration",
        model_id="jev-1.13-free",
        decision_kind=state.decision_kind,
        minimum_top_probability=0.7,
        policy_version="1",
        provider="opencode",
    )
    kwargs = {"model": response, "provider": "opencode"}

    def evaluate(profile):
        return recommend("sample.decision", state, candidates, calibration=profile, **kwargs)

    assert evaluate(calibration).status == Status.RECOMMENDED
    for field in ("provider", "region", "game_version", "difficulty_id", "policy_version"):
        assert evaluate(calibration.model_copy(update={field: None})).status == Status.NEEDS_REVIEW
    assert (
        evaluate(calibration.model_copy(update={"provider": "typesafe"})).status
        == Status.NEEDS_REVIEW
    )


def test_split_leak_and_inconsistent_labels_are_rejected():
    label = {
        "run_id": "sample.run",
        "decision_id": "sample.first",
        "split": "calibration",
        "legal_candidate_ids": ["sample.a"],
        "acceptable_candidate_ids": ["sample.a"],
    }
    data = {"schema_version": 1, "dataset_id": "sample.labels", "labels": [label]}
    with pytest.raises(ValidationError, match="different splits"):
        Dataset.model_validate(
            {**data, "labels": [label, {**label, "split": "test", "decision_id": "sample.second"}]}
        )
    with pytest.raises(ValidationError, match="explicitly labeled legal"):
        Dataset.model_validate(
            {**data, "labels": [{**label, "acceptable_candidate_ids": ["sample.b"]}]}
        )
