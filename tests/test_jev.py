from __future__ import annotations

import json

import httpx
import pytest

from arknights_ai import jev
from arknights_ai.config import AppConfig, Theme
from arknights_ai.engine.themes.base import Candidate, DecisionPoint, ThemeState
from arknights_ai.protocol import (
    Action,
    ActionKind,
    Element,
    ElementKind,
    InputStep,
    Observation,
    ScreenKind,
    WindowInfo,
)


def make_config(**overrides) -> AppConfig:
    data = {
        "theme": Theme.SARKAZ,
        "model_id": "jev-test",
        "endpoint": "https://example.invalid/systemone",
    }
    data.update(overrides)
    return AppConfig(**data)


def make_decision() -> DecisionPoint:
    def action(element_id: str) -> Action:
        return Action(
            observation_seq=3,
            kind=ActionKind.SELECT_NODE,
            expected_screen=ScreenKind.MAP,
            steps=[InputStep(op="click", element_id=element_id)],
        )

    return DecisionPoint(
        decision_id="decision-1",
        observation_seq=3,
        kind="strategy",
        instruction="Choose the next node.",
        candidates=[
            Candidate(
                candidate_id="node-a",
                label="Emergency Ops",
                description="Hard fight, better reward.",
                action=action("node-a"),
                priority=1,
            ),
            Candidate(
                candidate_id="node-b",
                label="Safe House",
                description="Restore hope.",
                action=action("node-b"),
                priority=5,
            ),
        ],
    )


def make_observation() -> Observation:
    return Observation(
        run_id="run-1",
        seq=3,
        window=WindowInfo(width=1280, height=720),
        screen=ScreenKind.MAP,
        confidence=0.95,
        theme_hint="Sarkaz",
        elements=[
            Element(
                id="node-a",
                kind=ElementKind.NODE,
                label="Emergency Ops",
                bounds={"x": 0.1, "y": 0.2, "width": 0.1, "height": 0.1},
            ),
            Element(
                id="node-b",
                kind=ElementKind.NODE,
                label="Safe House",
                bounds={"x": 0.3, "y": 0.2, "width": 0.1, "height": 0.1},
            ),
        ],
        resources={"floor": 2, "hope": 4, "values": {"parts": 2}},
        evidence=["Floor 2", "Safe House available"],
    )


def make_state(config: AppConfig) -> ThemeState:
    return ThemeState(run_id="run-1", theme=Theme.SARKAZ, config=config, phase="map")


def system_one_response(request: dict, *, choice: str = "node-b", **updates) -> dict:
    criteria = request["questions"]["pick"]["criteria"]
    probabilities = {key: 0.0 for key in criteria}
    others = [key for key in criteria if key != choice]
    chosen_probability = 0.8 if others else 1.0
    probabilities[choice] = chosen_probability
    remaining = 1.0 - chosen_probability
    if others:
        for key in others:
            probabilities[key] = remaining / len(others)
    response = {
        "model": request["model"],
        "answers": {
            "pick": {
                "type": "choice",
                "choice": choice,
                "confidence": 0.88,
                "probabilities": probabilities,
            }
        },
        "usage": {"input_tokens": 9, "output_tokens": 3, "provider_extra": True},
    }
    response["answers"]["pick"].update(updates)
    return response


def test_mock_choice_is_deterministic() -> None:
    client = jev.JevClient(make_config(), mock=True)
    result = client.choose(make_decision(), make_observation(), make_state(make_config()))
    assert result.candidate_id == "node-b"
    assert result.model == "mock-v1"
    assert result.confidence == 1.0


def test_build_request_minimizes_state_and_lists_candidates() -> None:
    config = make_config()
    request = jev.build_request(config, make_decision(), make_observation(), make_state(config))
    question = request.questions["pick"]
    assert set(question.criteria) == {"node-a", "node-b"}
    assert question.criteria["node-b"]["label"] == "Safe House"
    assert request.state["theme"] == "Sarkaz"
    assert request.state["resources"]["hope"] == 4
    assert "path" not in json.dumps(request.model_dump(mode="json")).lower()
    assert "base64" not in request.model_dump_json().lower()


def test_real_system_one_choice_validates_and_redacts_key(monkeypatch) -> None:
    secret = "fixture-secret-key"
    monkeypatch.setenv("JEV_API_KEY", secret)
    captured = {}

    def respond(request: httpx.Request) -> httpx.Response:
        captured["authorization"] = request.headers["authorization"]
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json=system_one_response(captured["body"]))

    config = make_config(endpoint="https://example.invalid/systemone", max_model_attempts=2)
    client = jev.JevClient(config, transport=httpx.MockTransport(respond), mock=False)
    result = client.choose(make_decision(), make_observation(), make_state(config))

    assert result.candidate_id == "node-b"
    assert result.confidence == 0.88
    assert result.model == "jev-test"
    assert captured["authorization"] == f"Bearer {secret}"
    assert secret not in result.model_dump_json()


def test_retry_after_rate_limit_then_success(monkeypatch) -> None:
    monkeypatch.setenv("JEV_API_KEY", "fixture-secret-key")
    monkeypatch.setattr(jev.time, "sleep", lambda _: None)
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        body = json.loads(request.content)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"}, json={})
        return httpx.Response(200, json=system_one_response(body))

    config = make_config(endpoint="https://example.invalid/systemone", max_model_attempts=2)
    client = jev.JevClient(config, transport=httpx.MockTransport(respond), mock=False)
    result = client.choose(make_decision(), make_observation(), make_state(config))
    assert result.candidate_id == "node-b"
    assert [attempt.outcome for attempt in result.attempts] == ["http_429", "ok"]


def test_invalid_choice_retries_then_reports_invalid_response(monkeypatch) -> None:
    monkeypatch.setenv("JEV_API_KEY", "fixture-secret-key")
    monkeypatch.setattr(jev.time, "sleep", lambda _: None)
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        body = json.loads(request.content)
        return httpx.Response(
            200,
            json=system_one_response(
                body,
                choice="node-b",
                probabilities={"node-a": 0.8, "node-b": 0.2},
            ),
        )

    config = make_config(endpoint="https://example.invalid/systemone", max_model_attempts=2)
    client = jev.JevClient(config, transport=httpx.MockTransport(respond), mock=False)
    with pytest.raises(jev.JevError) as error:
        client.choose(make_decision(), make_observation(), make_state(config))
    assert error.value.code == "invalid_response"
    assert len(calls) == 2
    assert [attempt.outcome for attempt in error.value.attempts] == [
        "invalid_response",
        "invalid_response",
    ]


def test_unauthorized_is_not_retried_and_never_exposes_key(monkeypatch) -> None:
    secret = "fixture-secret-key"
    monkeypatch.setenv("JEV_API_KEY", secret)
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(401, json={"error": "bad key"})

    config = make_config(endpoint="https://example.invalid/systemone", max_model_attempts=2)
    client = jev.JevClient(config, transport=httpx.MockTransport(respond), mock=False)
    with pytest.raises(jev.JevError) as error:
        client.choose(make_decision(), make_observation(), make_state(config))
    assert error.value.code == "credential_rejected"
    assert len(calls) == 1
    assert secret not in str(error.value)


def test_missing_credential_fails_before_request(monkeypatch) -> None:
    monkeypatch.delenv("JEV_API_KEY", raising=False)
    config = make_config()
    client = jev.JevClient(config, transport=None, mock=False)
    with pytest.raises(jev.JevError) as error:
        client.choose(make_decision(), make_observation(), make_state(config))
    assert error.value.code == "credential_missing"


def test_response_validation_rejects_probability_drift() -> None:
    config = make_config()
    request = jev.build_request(config, make_decision(), make_observation(), make_state(config))
    response = jev.Response.model_validate(
        system_one_response(
            request.model_dump(mode="json"),
            probabilities={"node-a": 0.8, "node-b": 0.5},
        )
    )
    with pytest.raises(ValueError, match="sum to one"):
        jev.validate_response(request, response)
