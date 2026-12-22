from __future__ import annotations

from collections import deque
from datetime import UTC, datetime

from arknights_ai.config import AppConfig
from arknights_ai.frontend import run_frontend_loop
from arknights_ai.protocol import (
    Action,
    ActionKind,
    ActionResult,
    Bounds,
    Element,
    ElementKind,
    Frame,
    FrameType,
    InputStep,
    Observation,
    Outcome,
    RunComplete,
    ScreenKind,
    WindowInfo,
    make_frame,
)


class FakeTransport:
    def __init__(self, responses: list[Frame]):
        self.responses = deque(responses)
        self.sent: list[Frame] = []
        self.closed = False

    def send(self, frame: Frame) -> None:
        self.sent.append(frame)

    def receive(self, timeout_s: float) -> Frame:
        if not self.responses:
            raise TimeoutError("no response")
        return self.responses.popleft()

    def close(self) -> None:
        self.closed = True


def observation(config: AppConfig, run_id: str, seq: int) -> Observation:
    return Observation(
        run_id=run_id,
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
                bounds=Bounds(x=0.1, y=0.1, width=0.2, height=0.1),
            )
        ],
    )


def click_action(seq: int = 0) -> Action:
    return Action(
        observation_seq=seq,
        kind=ActionKind.CLICK,
        steps=[InputStep(op="click", element_id="btn-start")],
        reason="test action",
    )


def test_loop_executes_actions_and_returns_complete():
    config = AppConfig(step_interval_ms=50, log_dir=__import__("pathlib").Path("var/test-logs"))
    transport = FakeTransport(
        [
            make_frame(FrameType.ACTION, click_action(0)),
            make_frame(
                FrameType.COMPLETE,
                RunComplete(run_id="run-1", outcome=Outcome.PASSED, completed_runs=1),
            ),
        ]
    )
    calls = []

    def execute(obs, action, live):
        calls.append((obs.seq, action.kind, live))
        return True, len(action.steps), None

    result = run_frontend_loop(
        config,
        transport,
        live=False,
        capture_fn=observation,
        execute_fn=execute,
        run_id="run-1",
        sleep_fn=lambda _: None,
    )

    assert result.outcome == Outcome.PASSED
    assert calls == [(0, ActionKind.CLICK, False)]
    types = [frame.type for frame in transport.sent]
    assert types == [FrameType.OBSERVATION, FrameType.ACTION_RESULT, FrameType.OBSERVATION]
    action_result = ActionResult.model_validate(transport.sent[1].payload)
    assert action_result.success is True
    assert action_result.executed_steps == 1


def test_loop_stops_when_backend_requests_stop_without_executing():
    config = AppConfig(step_interval_ms=50, log_dir=__import__("pathlib").Path("var/test-logs"))
    transport = FakeTransport(
        [
            make_frame(
                FrameType.ACTION, Action(observation_seq=0, kind=ActionKind.STOP, reason="done")
            )
        ]
    )
    calls = []
    result = run_frontend_loop(
        config,
        transport,
        capture_fn=observation,
        execute_fn=lambda *args: calls.append(args) or (True, 1, None),
        run_id="run-stop",
        sleep_fn=lambda _: None,
    )
    assert result.outcome == Outcome.STOPPED
    assert calls == []
    assert transport.sent[1].type == FrameType.ACTION_RESULT


def test_execute_failure_is_reported_and_iteration_limit_stops():
    config = AppConfig(step_interval_ms=50, log_dir=__import__("pathlib").Path("var/test-logs"))
    transport = FakeTransport([make_frame(FrameType.ACTION, click_action(0))])
    result = run_frontend_loop(
        config,
        transport,
        capture_fn=observation,
        execute_fn=lambda *args: (False, 0, "input_failed"),
        run_id="run-fail",
        max_iterations=1,
        sleep_fn=lambda _: None,
    )
    assert result.outcome == Outcome.STOPPED
    assert "limit" in result.message
    result_frame = next(frame for frame in transport.sent if frame.type == FrameType.ACTION_RESULT)
    parsed = ActionResult.model_validate(result_frame.payload)
    assert parsed.success is False
    assert parsed.error == "input_failed"
    assert transport.sent[-1].type == FrameType.STOP


def test_capture_exception_stops_backend():
    config = AppConfig(step_interval_ms=50, log_dir=__import__("pathlib").Path("var/test-logs"))
    transport = FakeTransport([])

    def broken_capture(config, run_id, seq):
        raise ValueError("no window")

    result = run_frontend_loop(
        config,
        transport,
        capture_fn=broken_capture,
        execute_fn=lambda *args: (True, 1, None),
        run_id="run-capture",
        sleep_fn=lambda _: None,
    )
    assert result.outcome == Outcome.ERROR
    assert transport.sent[-1].type == FrameType.STOP
    assert "no window" in result.message


def test_loop_focuses_game_before_each_capture_when_requested():
    config = AppConfig(step_interval_ms=50, log_dir=__import__("pathlib").Path("var/test-logs"))
    transport = FakeTransport(
        [
            make_frame(
                FrameType.COMPLETE,
                RunComplete(run_id="run-focus", outcome=Outcome.STOPPED),
            )
        ]
    )
    events: list[str] = []

    def focus():
        events.append("focus")

    def capture(config, run_id, seq):
        events.append("capture")
        return observation(config, run_id, seq)

    result = run_frontend_loop(
        config,
        transport,
        capture_fn=capture,
        execute_fn=lambda *args: (True, 1, None),
        focus_fn=focus,
        run_id="run-focus",
        sleep_fn=lambda _: None,
    )

    assert events == ["focus", "capture"]
    assert result.outcome == Outcome.STOPPED
