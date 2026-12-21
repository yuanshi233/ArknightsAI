from uuid import uuid4

from pydantic import Field

from .jev import (
    DEFAULT_MODELS,
    MAX_CANDIDATES,
    Gateway,
    ModelRun,
    Provider,
    build_request,
    read_api_key,
)
from .knowledge import ThemePack
from .recorder import Recorder
from .state import Contract, GameState, Id
from .strategy import Calibration, CandidateSet, Recommendation, generate_candidates, recommend


class Analysis(Contract):
    candidates: CandidateSet
    recommendation: Recommendation
    model_run: ModelRun | None


class ChoiceRecord(Contract):
    decision_id: Id
    candidate_id: Id


class Observation(Contract):
    run_id: Id
    decision_id: Id | None = None
    result: str = Field(min_length=1, max_length=1000)


def analyze(
    recorder: Recorder,
    state: GameState,
    pack: ThemePack,
    provider: Provider = "mock",
    model_id: Id | None = None,
    decision_id: Id | None = None,
    calibration: Calibration | None = None,
    online: bool = False,
) -> Analysis:
    if provider != "mock" and not online:
        raise ValueError("online analysis requires explicit authorization")
    model_id = model_id or DEFAULT_MODELS.get(provider)
    if not model_id:
        raise ValueError("a model ID is required for this provider")
    recorder.save_snapshot(state)
    candidates = generate_candidates(state, pack)
    decision_id = decision_id or uuid4().hex
    start = {
        "snapshot_id": state.snapshot_id,
        "candidates": candidates.model_dump(mode="json"),
        "provider": provider,
        "model": model_id,
        "calibration": calibration.model_dump(mode="json", exclude_none=True)
        if calibration
        else None,
    }
    if not recorder.begin_decision(state, decision_id, start):
        try:
            return Analysis.model_validate(recorder.read_event("analysis", decision_id)["payload"])
        except KeyError as exc:
            raise ValueError(
                "decision is already in progress or interrupted; use a new ID"
            ) from exc
    model_run, error = None, None
    if not candidates.missing and len(candidates.candidates) > 1:
        if len(candidates.candidates) > MAX_CANDIDATES:
            error = "local_candidate_budget_exceeded"
        else:
            request = build_request(model_id, state, pack, candidates)
            key = read_api_key(provider) if provider != "mock" else None
            model_run = Gateway(provider).evaluate(request, key)
            error = model_run.error
    result = Analysis(
        candidates=candidates,
        recommendation=recommend(
            decision_id,
            state,
            candidates,
            model_run.response if model_run else None,
            error,
            calibration if provider != "mock" else None,
            provider=provider,
        ),
        model_run=model_run,
    )
    recorder.append(state.run_id, "analysis", decision_id, result.model_dump(mode="json"))
    return result


def record_choice(recorder: Recorder, choice: ChoiceRecord) -> dict:
    event = recorder.read_event("analysis", choice.decision_id)
    analysis = Analysis.model_validate(event["payload"])
    state = recorder.load_snapshot(analysis.recommendation.snapshot_id)
    payload = choice.model_dump(mode="json")
    payload["listed_candidate"] = any(
        candidate.candidate_id == choice.candidate_id
        for candidate in analysis.candidates.candidates
    )
    recorder.append(state.run_id, "user_choice", choice.decision_id, payload)
    return payload


def record_observation(recorder: Recorder, observation: Observation, final: bool = False) -> dict:
    payload = observation.model_dump(mode="json")
    if observation.decision_id:
        event = recorder.read_event("analysis", observation.decision_id)
        analysis = Analysis.model_validate(event["payload"])
        if recorder.load_snapshot(analysis.recommendation.snapshot_id).run_id != observation.run_id:
            raise ValueError("decision belongs to another run")
    recorder.append(
        observation.run_id,
        "run_ended" if final else "outcome",
        observation.run_id if final else uuid4().hex,
        payload,
    )
    return payload
