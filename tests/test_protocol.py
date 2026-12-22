from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from arknights_ai.protocol import (
    Action,
    ActionKind,
    Bounds,
    Element,
    ElementKind,
    FrameType,
    InputStep,
    Observation,
    Outcome,
    RunComplete,
    ScreenKind,
    WindowInfo,
    decode_frame,
    encode_frame,
    make_frame,
    payload_frame,
)


def make_observation(seq: int = 0) -> Observation:
    return Observation(
        run_id="run-1",
        seq=seq,
        captured_at=datetime.now(UTC),
        window=WindowInfo(width=1280, height=720),
        screen=ScreenKind.MAIN_MENU,
        confidence=0.9,
        elements=[
            Element(
                id="btn-start",
                kind=ElementKind.BUTTON,
                label="开始探索",
                bounds=Bounds(x=0.8, y=0.8, width=0.1, height=0.1),
            )
        ],
    )


def test_frame_roundtrip_preserves_observation():
    observation = make_observation(3)
    frame = make_frame(FrameType.OBSERVATION, observation)
    decoded = decode_frame(encode_frame(frame))
    assert decoded.type == FrameType.OBSERVATION
    parsed = payload_frame(decoded, FrameType.OBSERVATION, Observation)
    assert parsed == observation


def test_bounds_and_unique_elements_are_validated():
    with pytest.raises(ValidationError):
        Bounds(x=0.9, y=0.1, width=0.2, height=0.1)
    element = Element(
        id="dup",
        kind=ElementKind.BUTTON,
        bounds=Bounds(x=0.0, y=0.0, width=0.1, height=0.1),
    )
    with pytest.raises(ValidationError, match="unique"):
        Observation(
            run_id="run-1",
            seq=0,
            window=WindowInfo(width=1280, height=720),
            elements=[element, element],
        )


def test_action_step_validation():
    with pytest.raises(ValidationError):
        InputStep(op="click")
    with pytest.raises(ValidationError):
        InputStep(op="swipe", x=0.1, y=0.2)
    with pytest.raises(ValidationError):
        InputStep(op="wait", duration_ms=0)
    with pytest.raises(ValidationError):
        Action(observation_seq=1, kind=ActionKind.CLICK, steps=[])
    with pytest.raises(ValidationError):
        Action(
            observation_seq=1,
            kind=ActionKind.STOP,
            steps=[InputStep(op="click", x=0.1, y=0.1)],
        )
    exit_action = Action(
        observation_seq=1,
        kind=ActionKind.EXIT_RUN,
        steps=[InputStep(op="click", element_id="btn-start")],
    )
    assert exit_action.kind == ActionKind.EXIT_RUN
    action = Action(
        observation_seq=1,
        kind=ActionKind.CLICK,
        steps=[InputStep(op="click", element_id="btn-start")],
    )
    assert action.kind == ActionKind.CLICK


def test_payload_frame_rejects_wrong_type():
    frame = make_frame(
        FrameType.COMPLETE,
        RunComplete(run_id="run-1", outcome=Outcome.PASSED),
    )
    with pytest.raises(ValueError, match="expected observation"):
        payload_frame(frame, FrameType.OBSERVATION, Observation)
