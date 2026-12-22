from __future__ import annotations

import sys
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import ValidationError

from .config import AppConfig
from .engine.themes import Candidate, DecisionPoint, ThemeState, ThemeTurn, get_theme_plugin
from .protocol import (
    Action,
    ActionKind,
    ActionResult,
    ErrorInfo,
    Frame,
    FrameType,
    Observation,
    Outcome,
    RunComplete,
    ScreenKind,
    decode_frame,
    encode_frame,
    make_frame,
    payload_frame,
)

Provider = Literal["jev", "mock"]

RECOVERY_LABELS = (
    "退出",
    "放弃",
    "返回",
    "确认",
    "确定",
    "返回主菜单",
    "结束探索",
    "结算",
)


@dataclass
class SessionStats:
    completed_runs: int = 0
    consecutive_failures: int = 0
    observations: int = 0
    jev_decisions: int = 0
    local_actions: int = 0
    decisions: list[dict[str, Any]] = field(default_factory=list)


class BackendError(Exception):
    def __init__(self, code: str, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


class BackendSession:
    def __init__(
        self,
        config: AppConfig,
        *,
        client: Any | None = None,
        provider: Provider = "jev",
    ):
        self.config = config
        self.client = client
        self.provider = provider
        self.plugin = get_theme_plugin(config.theme)
        self.pack_id = ""
        if config.asset_region and config.asset_game_version:
            from pathlib import Path

            from .assets import find_pack, load_pack

            found = find_pack(
                Path(config.asset_dir),
                config.theme.value,
                region=config.asset_region,
                game_version=config.asset_game_version,
            )
            if found is None:
                raise ValueError("asset_pack_mismatch")
            pack_dir, _ = found
            self.pack_id = load_pack(pack_dir).pack_id
        self.state: ThemeState | None = None
        self.stats = SessionStats()
        self.finished = False
        self._last_seq: int | None = None
        self._last_run_id: str | None = None
        self._pending_decision: DecisionPoint | None = None
        self._last_action_result: ActionResult | None = None

    def _complete(self, complete: RunComplete) -> Frame:
        completed = max(complete.completed_runs, self.stats.completed_runs)
        self.stats.completed_runs = completed
        remaining = max(0, self.config.starts_count - completed)
        summary = dict(complete.summary)
        summary.update(
            {
                "observations": self.stats.observations,
                "jev_decisions": self.stats.jev_decisions,
                "local_actions": self.stats.local_actions,
            }
        )
        summary.setdefault("consecutive_failures", self.stats.consecutive_failures)
        if self.pack_id:
            summary.setdefault("asset_pack_id", self.pack_id)
        payload = complete.model_copy(
            update={
                "completed_runs": completed,
                "remaining_runs": remaining,
                "summary": summary,
            }
        )
        self.finished = True
        return make_frame(FrameType.COMPLETE, payload)

    def _error(self, code: str, message: str, *, retryable: bool = False) -> Frame:
        return make_frame(
            FrameType.ERROR,
            ErrorInfo(code=code, message=message, retryable=retryable),
        )

    def _safe_recovery(self, observation: Observation, code: str, message: str) -> Frame:
        self.stats.consecutive_failures += 1
        self.stats.decisions.append(
            {"kind": "recovery", "code": code, "message": message, "seq": observation.seq}
        )
        if self.stats.consecutive_failures >= self.config.max_consecutive_failures:
            return self._complete(
                RunComplete(
                    run_id=observation.run_id,
                    outcome=Outcome.ERROR,
                    message=f"{code}: {message}",
                    completed_runs=self.stats.completed_runs,
                    remaining_runs=max(0, self.config.starts_count - self.stats.completed_runs),
                )
            )
        recovery_element = self._find_recovery_element(observation)
        if recovery_element is None:
            return self._complete(
                RunComplete(
                    run_id=observation.run_id,
                    outcome=Outcome.ERROR,
                    message=f"{code}: {message}; safe exit unavailable",
                    completed_runs=self.stats.completed_runs,
                    remaining_runs=max(0, self.config.starts_count - self.stats.completed_runs),
                )
            )
        action = Action(
            observation_seq=observation.seq,
            kind=ActionKind.EXIT_RUN,
            steps=[{"op": "click", "element_id": recovery_element.id}],
            expected_screen=None,
            source="local",
            reason=f"recovery:{code}",
            metadata={
                "run_finished": True,
                "outcome": Outcome.FAILED.value,
                "recovery": True,
                "error_code": code,
            },
        )
        self.state = None
        return make_frame(FrameType.ACTION, action)

    @staticmethod
    def _find_recovery_element(observation: Observation):
        if observation.screen == ScreenKind.UNKNOWN:
            return None
        for label in RECOVERY_LABELS:
            for element in observation.elements:
                if element.enabled and label in element.label:
                    return element
        return None

    def _new_session_state(self, observation: Observation) -> ThemeState:
        state = self.plugin.initial_state(observation.run_id, self.config)
        return state.model_copy(
            update={
                "completed_runs": self.stats.completed_runs,
                "consecutive_failures": self.stats.consecutive_failures,
            }
        )

    def _mock_choice(self, decision: DecisionPoint) -> Candidate:
        ranked = sorted(
            decision.candidates,
            key=lambda candidate: (
                -candidate.priority,
                candidate.candidate_id,
            ),
        )
        return ranked[0]

    def _model_choice(
        self, decision: DecisionPoint, observation: Observation, state: ThemeState
    ) -> Candidate:
        if self.provider == "mock":
            return self._mock_choice(decision)
        if self.client is None:
            from .jev import JevClient

            self.client = JevClient(self.config)
        result = self.client.choose(decision, observation, state)
        candidate_id = result if isinstance(result, str) else result.candidate_id
        candidate = next(
            (item for item in decision.candidates if item.candidate_id == candidate_id),
            None,
        )
        if candidate is None:
            raise BackendError("illegal_model_choice", f"unknown candidate: {candidate_id}")
        return candidate

    @staticmethod
    def _validate_action(action: Action, observation: Observation) -> None:
        if action.observation_seq != observation.seq:
            raise BackendError(
                "stale_action",
                f"action seq {action.observation_seq} does not match observation {observation.seq}",
            )
        elements = {element.id: element for element in observation.elements}
        for step in action.steps:
            if step.op == "click" and step.element_id is not None:
                element = elements.get(step.element_id)
                if element is None:
                    raise BackendError("unknown_element", f"element not present: {step.element_id}")
                if not element.enabled:
                    raise BackendError("disabled_element", f"element disabled: {step.element_id}")

    def _finish_run_if_needed(self, action: Action, observation: Observation) -> Frame | None:
        if not action.metadata.get("run_finished"):
            return None
        if action.metadata.get("recovery"):
            self.state = None
            return None
        outcome = str(action.metadata.get("outcome") or Outcome.FAILED.value)
        try:
            parsed_outcome = Outcome(outcome)
        except ValueError:
            parsed_outcome = Outcome.FAILED
        reported_completed = action.metadata.get("completed_runs")
        reported_failures = action.metadata.get("consecutive_failures")
        if isinstance(reported_completed, int):
            self.stats.completed_runs = max(self.stats.completed_runs + 1, reported_completed)
        else:
            self.stats.completed_runs += 1
        if isinstance(reported_failures, int):
            self.stats.consecutive_failures = max(0, reported_failures)
        elif parsed_outcome == Outcome.FAILED:
            self.stats.consecutive_failures += 1
        remaining = max(0, self.config.starts_count - self.stats.completed_runs)
        self.state = None
        if remaining == 0:
            return self._complete(
                RunComplete(
                    run_id=observation.run_id,
                    outcome=parsed_outcome,
                    message="requested runs completed",
                    completed_runs=self.stats.completed_runs,
                    remaining_runs=0,
                )
            )
        return None

    def _emit_action(self, action: Action, observation: Observation) -> Frame:
        self._validate_action(action, observation)
        if action.source == "local":
            self.stats.local_actions += 1
        terminal = self._finish_run_if_needed(action, observation)
        if terminal is not None:
            return terminal
        return make_frame(FrameType.ACTION, action)

    def _apply_decision(self, decision: DecisionPoint, observation: Observation) -> Frame:
        if len(decision.candidates) == 1:
            candidate = decision.candidates[0]
            action = candidate.action.model_copy(
                update={
                    "observation_seq": observation.seq,
                    "source": "local",
                    "decision_ref": decision.decision_id,
                    "reason": candidate.label,
                    "metadata": {
                        **candidate.action.metadata,
                        "candidate_id": candidate.candidate_id,
                        "single_candidate": True,
                    },
                }
            )
            return self._emit_action(action, observation)
        try:
            candidate = self._model_choice(decision, observation, self.state)  # type: ignore[arg-type]
            self.stats.jev_decisions += 1
        except Exception as exc:
            code = getattr(exc, "code", type(exc).__name__)
            message = getattr(exc, "message", str(exc))
            return self._safe_recovery(observation, str(code), str(message))
        self._pending_decision = decision
        self.stats.decisions.append(
            {
                "seq": observation.seq,
                "screen": observation.screen.value,
                "decision_id": decision.decision_id,
                "kind": decision.kind,
                "chosen": candidate.candidate_id,
            }
        )
        action = candidate.action.model_copy(
            update={
                "observation_seq": observation.seq,
                "source": "jev",
                "decision_ref": decision.decision_id,
                "reason": candidate.label,
                "metadata": {
                    **candidate.action.metadata,
                    "candidate_id": candidate.candidate_id,
                    "decision_kind": decision.kind,
                },
            }
        )
        return self._emit_action(action, observation)

    def handle_observation(self, observation: Observation | dict[str, Any]) -> Frame:
        if not isinstance(observation, Observation):
            observation = Observation.model_validate(observation)
        if self.finished:
            return self._error("session_finished", "backend session already completed")
        self.stats.observations += 1
        if self._last_run_id == observation.run_id and self._last_seq is not None:
            if observation.seq <= self._last_seq:
                return self._error(
                    "stale_observation",
                    f"observation seq {observation.seq} is not after {self._last_seq}",
                )
        if observation.run_id != self._last_run_id:
            self.state = None
            self._last_run_id = observation.run_id
            self._last_seq = None
        self._last_seq = observation.seq

        if self._last_action_result is not None:
            result = self._last_action_result
            self._last_action_result = None
            if not result.success:
                return self._safe_recovery(
                    observation,
                    "frontend_action_failed",
                    result.error or "frontend could not execute action",
                )

        if observation.screen == ScreenKind.UNKNOWN or observation.confidence < 0.2:
            return self._safe_recovery(
                observation,
                "unknown_screen",
                "screen recognition confidence is insufficient",
            )

        if self.state is None or self.state.run_id != observation.run_id:
            self.state = self._new_session_state(observation)
        try:
            turn: ThemeTurn = self.plugin.step(self.state, observation, self.config)
        except Exception as exc:
            return self._safe_recovery(
                observation, "theme_engine_error", f"{type(exc).__name__}: {exc}"
            )
        if turn.complete is not None:
            self.stats.decisions.append(
                {
                    "seq": observation.seq,
                    "screen": observation.screen.value,
                    "complete": turn.complete.outcome.value,
                }
            )
            return self._complete(turn.complete)
        if turn.decision is not None:
            self._pending_decision = turn.decision
            return self._apply_decision(turn.decision, observation)
        if turn.action is not None:
            self.stats.decisions.append(
                {
                    "seq": observation.seq,
                    "screen": observation.screen.value,
                    "action": turn.action.kind.value,
                    "reason": turn.action.reason,
                }
            )
            if turn.action.kind == ActionKind.STOP:
                return self._safe_recovery(
                    observation,
                    str(turn.action.metadata.get("error") or "stopped"),
                    turn.action.reason or "theme requested stop",
                )
            return self._emit_action(turn.action, observation)
        return self._error("empty_theme_turn", "theme plugin returned no outcome")

    def handle_action_result(self, result: ActionResult | dict[str, Any]) -> Frame | None:
        if not isinstance(result, ActionResult):
            result = ActionResult.model_validate(result)
        self._last_action_result = result
        if self._pending_decision is not None and result.success:
            self._pending_decision = None
        return None

    def handle_frame(self, frame: Frame) -> Frame | None:
        if frame.type == FrameType.OBSERVATION:
            return self.handle_observation(payload_frame(frame, FrameType.OBSERVATION, Observation))
        if frame.type == FrameType.ACTION_RESULT:
            return self.handle_action_result(
                payload_frame(frame, FrameType.ACTION_RESULT, ActionResult)
            )
        if frame.type == FrameType.STOP:
            self.finished = True
            return None
        return self._error("unsupported_frame", f"unexpected frame type: {frame.type.value}")


def serve_stdio(
    config: AppConfig,
    *,
    provider: Provider = "jev",
    input_stream=None,
    output_stream=None,
) -> int:
    source = input_stream or sys.stdin.buffer
    sink = output_stream or sys.stdout.buffer
    session = BackendSession(config, provider=provider)
    while True:
        line = source.readline()
        if not line:
            return 0
        if not line.strip():
            continue
        try:
            frame = decode_frame(line)
            response = session.handle_frame(frame)
        except (ValidationError, ValueError) as exc:
            response = make_frame(
                FrameType.ERROR,
                ErrorInfo(code="invalid_frame", message=str(exc), retryable=False),
            )
        except Exception as exc:
            response = make_frame(
                FrameType.ERROR,
                ErrorInfo(code=type(exc).__name__, message=str(exc), retryable=False),
            )
        if response is not None:
            sink.write(encode_frame(response))
            sink.flush()
        if session.finished and response is not None and response.type == FrameType.COMPLETE:
            return 0


if __name__ == "__main__":
    raise SystemExit("use: arknights-ai backend --stdio --config CONFIG")
