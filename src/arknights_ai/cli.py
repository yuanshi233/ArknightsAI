import argparse
import json
import sqlite3
import sys
from pathlib import Path

from platformdirs import user_data_path
from pydantic import ValidationError

from .application import ChoiceRecord, Observation, analyze, record_choice, record_observation
from .benchmark import Dataset, evaluate_dataset
from .demo import record_demo
from .evaluation import evaluate_history
from .knowledge import ThemePack, read_json
from .ocr_benchmark import benchmark_screenshots
from .recorder import Recorder
from .state import GameState
from .strategy import Calibration


def default_db() -> Path:
    return user_data_path("ArknightsAI", appauthor=False) / "runs.sqlite3"


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="arknights-ai")
    root.add_argument("--db", type=Path, default=default_db())
    commands = root.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo", help="record and replay three synthetic decisions offline")
    demo.add_argument("--theme", choices=("sample.alpha", "sample.beta"), default="sample.alpha")
    validate = commands.add_parser("validate-pack", help="validate and summarize a theme pack")
    validate.add_argument("pack", type=Path)
    ingest = commands.add_parser("import-state", help="save a versioned state snapshot")
    ingest.add_argument("state", type=Path)
    decision = commands.add_parser("analyze", help="rank legal candidates and record the decision")
    decision.add_argument("snapshot_id")
    decision.add_argument("pack", type=Path)
    decision.add_argument("--provider", choices=("mock", "opencode", "typesafe"), default="mock")
    decision.add_argument("--model")
    decision.add_argument("--decision-id")
    decision.add_argument("--calibration", type=Path)
    decision.add_argument(
        "--online", action="store_true", help="allow sending minimized state to the provider"
    )
    commands.add_parser("list-runs", help="list recent runs")
    evaluate = commands.add_parser("evaluate", help="summarize the evidence in one recorded run")
    evaluate.add_argument("run_id")
    benchmark = commands.add_parser("benchmark", help="evaluate a labeled, run-separated dataset")
    benchmark.add_argument("dataset", type=Path)
    ocr = commands.add_parser("benchmark-ocr", help="compare local OCR with labeled screenshots")
    ocr.add_argument("dataset", type=Path)
    ocr.add_argument("pack", type=Path)
    for name in ("history", "export"):
        command = commands.add_parser(name, help="read a run without sending a model request")
        command.add_argument("run_id")
        if name == "history":
            command.add_argument("--after", type=int, default=0)
        else:
            command.add_argument("--output", type=Path)
    choice = commands.add_parser("record-choice")
    choice.add_argument("decision_id")
    choice.add_argument("candidate_id")
    outcome = commands.add_parser("record-outcome")
    outcome.add_argument("run_id")
    outcome.add_argument("result")
    outcome.add_argument("--decision-id")
    outcome.add_argument("--final", action="store_true")
    return root


def execute(args):
    if args.command == "benchmark-ocr":
        return benchmark_screenshots(
            args.dataset, ThemePack.model_validate_json(read_json(args.pack))
        )
    if args.command == "validate-pack":
        pack = ThemePack.model_validate_json(read_json(args.pack))
        return {
            "theme_id": pack.theme_id,
            "region": pack.region,
            "version": pack.data_version,
            "completeness": pack.completeness,
            "entry_count": len(pack.entries),
        }
    recorder = Recorder(args.db)
    if args.command == "demo":
        return record_demo(recorder, args.theme)
    if args.command == "import-state":
        state = GameState.model_validate_json(read_json(args.state))
        recorder.save_snapshot(state)
        return {"snapshot_id": state.snapshot_id, "run_id": state.run_id}
    if args.command == "analyze":
        calibration = (
            Calibration.model_validate_json(read_json(args.calibration))
            if args.calibration
            else None
        )
        return analyze(
            recorder,
            recorder.load_snapshot(args.snapshot_id),
            ThemePack.model_validate_json(read_json(args.pack)),
            provider=args.provider,
            model_id=args.model,
            decision_id=args.decision_id,
            calibration=calibration,
            online=args.online,
        ).model_dump(mode="json")
    if args.command == "list-runs":
        return recorder.list_runs()
    if args.command == "evaluate":
        return evaluate_history(recorder.export(args.run_id))
    if args.command == "benchmark":
        return evaluate_dataset(recorder, Dataset.model_validate_json(read_json(args.dataset)))
    if args.command == "history":
        return recorder.history(args.run_id, after=max(0, args.after))
    if args.command == "export":
        data = recorder.export(args.run_id)
        if not args.output:
            return data
        with args.output.open("x", encoding="utf-8") as output:
            json.dump(data, output, ensure_ascii=False, indent=2)
        return {"run_id": args.run_id, "event_count": len(data["events"])}
    if args.command == "record-choice":
        return record_choice(
            recorder, ChoiceRecord(decision_id=args.decision_id, candidate_id=args.candidate_id)
        )
    return record_observation(
        recorder,
        Observation(run_id=args.run_id, decision_id=args.decision_id, result=args.result),
        final=args.final,
    )


def main() -> int:
    args = parser().parse_args()
    try:
        print(json.dumps(execute(args), ensure_ascii=True, allow_nan=False))
    except ValidationError as exc:
        for error in exc.errors(include_url=False, include_input=False, include_context=False):
            location = ".".join(map(str, error["loc"]))
            print(f"Invalid data at {location}: {error['type']}", file=sys.stderr)
        return 2
    except (OSError, sqlite3.Error, KeyError, ValueError) as exc:
        detail = str(exc) if isinstance(exc, (KeyError, ValueError)) else type(exc).__name__
        print(detail, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
