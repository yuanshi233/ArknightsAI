import json
import sqlite3
import sys
import tempfile
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from arknights_ai.application import (
    ChoiceRecord,
    Observation,
    analyze,
    record_choice,
    record_observation,
)
from arknights_ai.automation import (
    advance_game,
    capture_game,
    capture_game_image,
    click_game,
    focus_game,
    game_status,
)
from arknights_ai.cli import default_db
from arknights_ai.demo import record_demo
from arknights_ai.evaluation import evaluate_history
from arknights_ai.jev import DEFAULT_MODELS, Provider, read_api_key
from arknights_ai.knowledge import ThemePack, read_json
from arknights_ai.perception import find_tesseract, inspect_image
from arknights_ai.recorder import Recorder
from arknights_ai.state import Contract, GameState

LIMIT = 257 * 1024
MAX_OUTPUT = 16 * 1024 * 1024


class RpcRequest(Contract):
    protocol_version: Literal[1]
    method: Literal[
        "status",
        "demo",
        "list_runs",
        "history",
        "import_state",
        "load_pack",
        "analyze",
        "record_choice",
        "record_outcome",
        "export",
        "inspect_image",
        "evaluate",
        "automation_status",
        "automation_focus",
        "automation_capture",
        "automation_click",
        "automation_observe",
        "automation_advance",
        "automation_maa_status",
        "automation_maa_start",
        "automation_maa_stop",
    ]
    params: dict


def _load_pack(params: dict) -> ThemePack:
    return ThemePack.model_validate_json(read_json(Path(params["pack_path"])))


def dispatch(request: RpcRequest, recorder: Recorder):
    method, params = request.method, request.params
    if method == "status":
        return {
            "providers": {
                "opencode": bool(read_api_key("opencode")),
                "typesafe": bool(read_api_key("typesafe")),
            },
            "models": DEFAULT_MODELS,
            "ocr_available": find_tesseract() is not None,
        }
    if method == "demo":
        theme = params.get("theme", "sample.alpha")
        if theme not in ("sample.alpha", "sample.beta"):
            raise ValueError("未知合成主题")
        return record_demo(recorder, theme)
    if method == "list_runs":
        return recorder.list_runs()
    if method == "history":
        return recorder.history(
            params["run_id"], after=max(0, int(params.get("after", 0))), limit=100
        )
    if method == "import_state":
        data = read_json(Path(params["path"])) if "path" in params else None
        state = (
            GameState.model_validate_json(data)
            if data is not None
            else GameState.model_validate(params["state"])
        )
        recorder.save_snapshot(state)
        return state.model_dump(mode="json")
    if method == "load_pack":
        return _load_pack(params).model_dump(mode="json")
    if method == "inspect_image":
        language = params.get("language", "eng")
        if language not in ("eng", "chi_sim", "eng+chi_sim"):
            raise ValueError("无效 OCR 语言")
        return inspect_image(
            Path(params["path"]),
            _load_pack(params) if "pack_path" in params else None,
            language,
            include_preview=params.get("include_preview") is True,
        )
    if method == "analyze":
        provider: Provider = params.get("provider", "mock")
        if provider not in ("mock", "opencode", "typesafe"):
            raise ValueError("未知模型服务")
        return analyze(
            recorder,
            recorder.load_snapshot(params["snapshot_id"]),
            _load_pack(params),
            provider=provider,
            model_id=params.get("model"),
            online=params.get("online") is True,
        ).model_dump(mode="json")
    if method == "record_choice":
        return record_choice(recorder, ChoiceRecord.model_validate(params))
    if method == "record_outcome":
        final = params.get("final") is True
        return record_observation(
            recorder,
            Observation.model_validate({k: v for k, v in params.items() if k != "final"}),
            final=final,
        )
    if method == "evaluate":
        return evaluate_history(recorder.export(params["run_id"]))
    if method == "export":
        data = recorder.export(params["run_id"])
        with Path(params["path"]).open("x", encoding="utf-8") as output:
            json.dump(data, output, ensure_ascii=False, indent=2, allow_nan=False)
        return {"event_count": len(data["events"])}
    if method == "automation_status":
        return game_status()
    if method == "automation_focus":
        return focus_game()
    if method == "automation_capture":
        return capture_game()
    if method == "automation_click":
        return click_game(round(params["x"]), round(params["y"]))
    if method == "automation_observe":
        language = params.get("language", "chi_sim")
        if language not in ("eng", "chi_sim", "eng+chi_sim"):
            raise ValueError("无效 OCR 语言")
        image, _ = capture_game_image()
        with tempfile.TemporaryDirectory(prefix="arknights-auto-") as tmp:
            path = Path(tmp) / "capture.jpg"
            image.convert("RGB").save(path, format="JPEG", quality=90)
            return inspect_image(
                path,
                _load_pack(params) if "pack_path" in params else None,
                language,
                include_preview=params.get("include_preview") is True,
            )
    if method == "automation_advance":
        language = params.get("language", "chi_sim")
        if language not in ("eng", "chi_sim", "eng+chi_sim"):
            raise ValueError("无效 OCR 语言")
        target_operator = str(params.get("target_operator", "")).strip()
        if not target_operator:
            raise ValueError("需要指定优先招募干员")
        return advance_game(language, target_operator)
    if method == "automation_maa_status":
        from arknights_ai.maa_backend import maa_status

        return maa_status()
    if method == "automation_maa_start":
        from arknights_ai.maa_backend import start_maa_worker

        return start_maa_worker(params)
    if method == "automation_maa_stop":
        from arknights_ai.maa_backend import stop_maa_worker

        return stop_maa_worker()


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--maa-worker":
        from arknights_ai.maa_backend import worker_main

        return worker_main(sys.argv[2])
    envelope: dict = {"protocol_version": 1}
    try:
        raw = sys.stdin.buffer.read(LIMIT + 1)
        if len(raw) > LIMIT:
            raise ValueError("请求超过大小限制")
        request = RpcRequest.model_validate_json(raw)
        envelope["result"] = dispatch(request, Recorder(default_db()))
    except ValidationError as exc:
        first = exc.errors(include_url=False, include_input=False, include_context=False)[0]
        envelope["error"] = (
            "输入无效：" + ".".join(map(str, first["loc"])) + "（" + first["type"] + "）"
        )
    except KeyError:
        envelope["error"] = "记录或字段不存在"
    except (OSError, sqlite3.Error, ValueError, TypeError) as exc:
        envelope["error"] = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
    response = json.dumps(envelope, ensure_ascii=True, allow_nan=False).encode("utf-8")
    if len(response) > MAX_OUTPUT:
        response = b'{"protocol_version":1,"error":"response too large"}'
    sys.stdout.buffer.write(response)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
