from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Literal

from .backend import BackendSession
from .config import AppConfig
from .protocol import (
    Action,
    ActionResult,
    Frame,
    FrameType,
    Observation,
    RunComplete,
    payload_frame,
)


def run_replay(
    observations: Iterable[Observation | dict[str, Any]],
    config: AppConfig,
    *,
    client: Any | None = None,
    provider: Literal["jev", "mock"] = "mock",
) -> dict[str, Any]:
    session = BackendSession(config, client=client, provider=provider)
    frames: list[Frame] = []
    actions: list[Action] = []
    results: list[ActionResult] = []
    complete: RunComplete | None = None
    errors: list[Frame] = []
    for item in observations:
        if session.finished:
            break
        observation = item if isinstance(item, Observation) else Observation.model_validate(item)
        frame = session.handle_observation(observation)
        frames.append(frame)
        if frame.type == FrameType.COMPLETE:
            complete = payload_frame(frame, FrameType.COMPLETE, RunComplete)
            break
        if frame.type == FrameType.ERROR:
            errors.append(frame)
            break
        if frame.type != FrameType.ACTION:
            continue
        action = payload_frame(frame, FrameType.ACTION, Action)
        elements = {element.id for element in observation.elements}
        missing = [
            step.element_id
            for step in action.steps
            if step.op == "click"
            and step.element_id is not None
            and step.element_id not in elements
        ]
        if action.observation_seq != observation.seq:
            result = ActionResult(
                action_id=action.action_id,
                success=False,
                error="stale action in replay",
            )
        elif missing:
            result = ActionResult(
                action_id=action.action_id,
                success=False,
                error=f"missing element IDs: {missing}",
            )
        else:
            result = ActionResult(
                action_id=action.action_id,
                success=True,
                executed_steps=len(action.steps),
            )
        actions.append(action)
        results.append(result)
        session.handle_action_result(result)
    return {
        "theme": config.theme.value,
        "frames": [frame.model_dump(mode="json") for frame in frames],
        "actions": [action.model_dump(mode="json") for action in actions],
        "results": [result.model_dump(mode="json") for result in results],
        "complete": complete.model_dump(mode="json") if complete is not None else None,
        "errors": [frame.model_dump(mode="json") for frame in errors],
        "finished": session.finished,
        "stats": {
            "observations": session.stats.observations,
            "jev_decisions": session.stats.jev_decisions,
            "local_actions": session.stats.local_actions,
            "completed_runs": session.stats.completed_runs,
            "consecutive_failures": session.stats.consecutive_failures,
        },
    }
