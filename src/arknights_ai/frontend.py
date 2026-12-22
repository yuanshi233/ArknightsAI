from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable, Protocol
from uuid import uuid4

from .config import AppConfig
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
    decode_frame,
    encode_frame,
    make_frame,
    payload_frame,
)

CaptureFn = Callable[[AppConfig, str, int], Observation]
ExecuteFn = Callable[[Observation, Action, bool], tuple[bool, int, str | None]]


class Transport(Protocol):
    def send(self, frame: Frame) -> None: ...

    def receive(self, timeout_s: float) -> Frame: ...

    def close(self) -> None: ...


class SubprocessTransport:
    def __init__(self, config: AppConfig, provider: str = "jev"):
        self.config = config
        self.provider = provider
        self._process: subprocess.Popen | None = None
        self._lines: queue.Queue[bytes | None] = queue.Queue()
        self._reader: threading.Thread | None = None
        self._stderr_file = None
        self._temp_dir: tempfile.TemporaryDirectory | None = None
        self._closed = False
        self._start()

    def _start(self) -> None:
        self._temp_dir = tempfile.TemporaryDirectory(prefix="arknights-ai-")
        config_path = Path(self._temp_dir.name) / "config.json"
        config_path.write_text(self.config.model_dump_json(), encoding="utf-8")
        stderr_path = Path(self._temp_dir.name) / "backend.stderr.log"
        self._stderr_file = stderr_path.open("ab")
        command = [
            sys.executable,
            "-m",
            "arknights_ai.cli",
            "backend",
            "--stdio",
            "--provider",
            self.provider,
            "--config",
            str(config_path),
        ]
        environment = dict(os.environ)
        environment["PYTHONUTF8"] = "1"
        self._process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self._stderr_file,
            env=environment,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()

    def _read_loop(self) -> None:
        assert self._process is not None and self._process.stdout is not None
        stdout = self._process.stdout
        try:
            while True:
                line = stdout.readline()
                if not line:
                    break
                self._lines.put(line)
        finally:
            self._lines.put(None)

    def send(self, frame: Frame) -> None:
        if self._closed or self._process is None or self._process.stdin is None:
            raise ValueError("transport_closed")
        if self._process.poll() is not None:
            raise ValueError(f"backend_exited:{self._process.returncode}")
        self._process.stdin.write(encode_frame(frame))
        self._process.stdin.flush()

    def receive(self, timeout_s: float) -> Frame:
        try:
            line = self._lines.get(timeout=timeout_s)
        except queue.Empty as exc:
            raise TimeoutError("backend_response_timeout") from exc
        if line is None:
            code = self._process.poll() if self._process is not None else None
            raise ValueError(f"backend_closed:{code}")
        return decode_frame(line)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        process = self._process
        if process is not None:
            try:
                if process.poll() is None and process.stdin is not None:
                    process.stdin.write(
                        encode_frame(make_frame(FrameType.STOP, {"reason": "frontend_closed"}))
                    )
                    process.stdin.flush()
            except OSError:
                pass
            try:
                if process.stdin is not None:
                    process.stdin.close()
            except OSError:
                pass
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
        if self._reader is not None:
            self._reader.join(timeout=1)
        if self._stderr_file is not None:
            self._stderr_file.close()
        if self._temp_dir is not None:
            self._temp_dir.cleanup()


def default_capture(config: AppConfig, run_id: str, seq: int) -> Observation:
    from .vision import capture_observation

    observation = capture_observation(config, run_id, seq)
    if isinstance(observation, Observation):
        return observation
    return Observation.model_validate(observation)


def _normalize_execute_result(value: Any) -> tuple[bool, int, str | None]:
    if isinstance(value, tuple):
        if len(value) == 3:
            return bool(value[0]), int(value[1]), value[2]
        if len(value) == 2:
            return bool(value[0]), int(value[1]), None
    if isinstance(value, dict):
        return (
            bool(value.get("success")),
            int(value.get("executed_steps", 0)),
            value.get("error"),
        )
    if isinstance(value, bool):
        return value, 0 if not value else 1, None
    raise TypeError("unsupported execute_action result")


def default_execute(
    observation: Observation, action: Action, live: bool
) -> tuple[bool, int, str | None]:
    from .win32 import execute_action

    return _normalize_execute_result(execute_action(observation, action, live=live))


def default_focus():
    from .win32 import focus_game

    return focus_game()


class SessionLog:
    def __init__(self, config: AppConfig, session_id: str):
        self.path: Path | None = None
        try:
            config.log_dir.mkdir(parents=True, exist_ok=True)
            self.path = config.log_dir / f"session-{session_id}.jsonl"
        except OSError:
            self.path = None

    def write(self, kind: str, payload: dict[str, Any]) -> None:
        if self.path is None:
            return
        record = {
            "at": datetime.now(UTC).isoformat(),
            "kind": kind,
            "payload": payload,
        }
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")


def run_frontend_loop(
    config: AppConfig,
    transport: Transport,
    *,
    live: bool = False,
    capture_fn: CaptureFn | None = None,
    execute_fn: ExecuteFn | None = None,
    focus_fn: Callable[[], Any] | None = None,
    run_id: str | None = None,
    max_iterations: int | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    log: SessionLog | None = None,
) -> RunComplete:
    run_id = run_id or uuid4().hex
    capture = capture_fn or default_capture
    execute = execute_fn or default_execute
    focus = focus_fn if focus_fn is not None else (default_focus if capture_fn is None else None)
    iteration_limit = max_iterations if max_iterations is not None else config.max_iterations
    logger = log or SessionLog(config, run_id)
    seq = 0
    iterations = 0
    started = time.monotonic()
    try:
        while True:
            if iteration_limit is not None and iterations >= iteration_limit:
                logger.write("limit_reached", {"iterations": iterations, "seq": seq})
                transport.send(make_frame(FrameType.STOP, {"reason": "iteration_limit"}))
                return RunComplete(
                    run_id=run_id,
                    outcome=Outcome.STOPPED,
                    message="frontend iteration limit reached",
                    summary={
                        "iterations": iterations,
                        "elapsed_s": round(time.monotonic() - started, 3),
                    },
                )
            try:
                if focus is not None:
                    try:
                        focus()
                    except Exception as exc:
                        logger.write("focus_warning", {"seq": seq, "error": str(exc)})
                observation = capture(config, run_id, seq)
                if not isinstance(observation, Observation):
                    observation = Observation.model_validate(observation)
                if observation.run_id != run_id:
                    observation = observation.model_copy(update={"run_id": run_id})
                if observation.seq != seq:
                    observation = observation.model_copy(update={"seq": seq})
            except Exception as exc:
                transport.send(
                    make_frame(
                        FrameType.STOP,
                        {"reason": "capture_failed", "message": f"{type(exc).__name__}: {exc}"},
                    )
                )
                logger.write("capture_error", {"seq": seq, "error": f"{type(exc).__name__}: {exc}"})
                return RunComplete(
                    run_id=run_id,
                    outcome=Outcome.ERROR,
                    message=f"capture failed: {type(exc).__name__}: {exc}",
                    summary={"iterations": iterations, "seq": seq},
                )
            transport.send(make_frame(FrameType.OBSERVATION, observation))
            logger.write("observation", observation.model_dump(mode="json"))
            try:
                response = transport.receive(config.action_timeout_ms / 1000)
            except Exception as exc:
                logger.write(
                    "transport_error", {"seq": seq, "error": f"{type(exc).__name__}: {exc}"}
                )
                return RunComplete(
                    run_id=run_id,
                    outcome=Outcome.ERROR,
                    message=f"backend receive failed: {type(exc).__name__}: {exc}",
                    summary={"iterations": iterations, "seq": seq},
                )
            if response.type == FrameType.COMPLETE:
                complete = payload_frame(response, FrameType.COMPLETE, RunComplete)
                logger.write("complete", complete.model_dump(mode="json"))
                return complete
            if response.type == FrameType.ERROR:
                error = payload_frame(response, FrameType.ERROR, ErrorInfo)
                logger.write("backend_error", error.model_dump(mode="json"))
                return RunComplete(
                    run_id=run_id,
                    outcome=Outcome.ERROR,
                    message=f"{error.code}: {error.message}",
                    summary={"iterations": iterations, "seq": seq},
                )
            if response.type == FrameType.STOP:
                logger.write("backend_stop", response.payload)
                return RunComplete(
                    run_id=run_id,
                    outcome=Outcome.STOPPED,
                    message=str(
                        response.payload.get("message")
                        or response.payload.get("reason")
                        or "stopped"
                    ),
                    summary={"iterations": iterations, "seq": seq},
                )
            if response.type != FrameType.ACTION:
                return RunComplete(
                    run_id=run_id,
                    outcome=Outcome.ERROR,
                    message=f"unexpected backend frame: {response.type.value}",
                    summary={"iterations": iterations, "seq": seq},
                )
            action = payload_frame(response, FrameType.ACTION, Action)
            logger.write("action", action.model_dump(mode="json"))
            if action.observation_seq != observation.seq:
                result = ActionResult(
                    action_id=action.action_id,
                    success=False,
                    executed_steps=0,
                    error="stale_action",
                )
                transport.send(make_frame(FrameType.ACTION_RESULT, result))
                logger.write("action_result", result.model_dump(mode="json"))
                iterations += 1
                seq += 1
                continue
            if action.kind in (ActionKind.STOP, ActionKind.NOOP):
                result = ActionResult(action_id=action.action_id, success=True, executed_steps=0)
                transport.send(make_frame(FrameType.ACTION_RESULT, result))
                logger.write("action_result", result.model_dump(mode="json"))
                return RunComplete(
                    run_id=run_id,
                    outcome=Outcome.STOPPED if action.kind == ActionKind.STOP else Outcome.RUNNING,
                    message=action.reason or action.kind.value,
                    summary={"iterations": iterations + 1, "seq": seq + 1},
                )
            try:
                success, executed_steps, error = execute(observation, action, live)
            except Exception as exc:
                success, executed_steps, error = False, 0, f"{type(exc).__name__}: {exc}"
            result = ActionResult(
                action_id=action.action_id,
                success=success,
                executed_steps=executed_steps,
                error=error,
            )
            transport.send(make_frame(FrameType.ACTION_RESULT, result))
            logger.write("action_result", result.model_dump(mode="json"))
            iterations += 1
            seq += 1
            sleep_fn(max(0.0, config.step_interval_ms / 1000))
    except KeyboardInterrupt:
        logger.write("interrupted", {"iterations": iterations, "seq": seq})
        try:
            transport.send(make_frame(FrameType.STOP, {"reason": "keyboard_interrupt"}))
        except Exception:
            pass
        return RunComplete(
            run_id=run_id,
            outcome=Outcome.STOPPED,
            message="interrupted by user",
            summary={"iterations": iterations, "seq": seq},
        )


def run_frontend(
    config: AppConfig,
    *,
    live: bool = False,
    provider: str = "jev",
    max_iterations: int | None = None,
) -> RunComplete:
    transport = SubprocessTransport(config, provider=provider)
    try:
        return run_frontend_loop(
            config,
            transport,
            live=live,
            max_iterations=max_iterations,
        )
    finally:
        transport.close()


def inspect_frontend(
    config: AppConfig,
    *,
    output: Path | None = None,
    iterations: int = 1,
    save_images: bool = False,
) -> dict[str, Any]:
    run_id = uuid4().hex
    observations: list[Observation] = []
    image_paths: list[str] = []
    target_dir = output or config.capture_dir
    if target_dir is not None:
        target_dir.mkdir(parents=True, exist_ok=True)
    for seq in range(max(1, iterations)):
        try:
            default_focus()
        except Exception:
            pass
        observation = default_capture(config, run_id, seq)
        observations.append(observation)
        if target_dir is not None:
            (target_dir / f"observation-{run_id}-{seq}.json").write_text(
                observation.model_dump_json(indent=2), encoding="utf-8"
            )
        if save_images and target_dir is not None:
            try:
                from .win32 import capture_game_image

                image, _ = capture_game_image()
                image_path = target_dir / f"frame-{run_id}-{seq}.png"
                image.save(image_path)
                image_paths.append(str(image_path))
            except Exception:
                pass
    result: dict[str, Any] = {
        "run_id": run_id,
        "count": len(observations),
        "observations": [observation.model_dump(mode="json") for observation in observations],
    }
    if image_paths:
        result["images"] = image_paths
    return result
