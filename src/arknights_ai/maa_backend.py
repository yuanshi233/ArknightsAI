from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from arknights_ai import automation

WORKER_FLAG = "--maa-worker"
SCREENCAP_FRAME_POOL = 2
MOUSE_POST_MESSAGE_WITH_CURSOR = 64
KEYBOARD_SEND_MESSAGE = 2
RUNNING_STATES = {"starting", "running", "stopping"}
THEMES = {"Phantom", "Mizuki", "Sami", "Sarkaz", "JieGarden", "BlackFlow"}

_cached_root: tuple[float, Path | None] | None = None


def _candidate_roots() -> list[Path]:
    candidates: list[Path] = []
    configured = os.environ.get("ARKNIGHTS_AI_MAA_ROOT", "").strip()
    if configured:
        candidates.append(Path(configured))
    local = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
    candidates.extend(
        (
            local / "MAA",
            local / "Programs" / "MAA",
            Path("C:/MAA"),
            Path("D:/MAA"),
        )
    )
    executable = shutil.which("MAA.exe")
    if executable:
        candidates.append(Path(executable).parent)
    for drive in "CDEFGH":
        root = Path(f"{drive}:/")
        try:
            entries = list(os.scandir(root))
        except OSError:
            continue
        for entry in entries:
            if entry.is_dir() and entry.name.lower().startswith("maa"):
                candidates.append(Path(entry.path))
    return candidates


def _valid_root(path: Path) -> bool:
    return (
        (path / "MaaCore.dll").is_file()
        and (path / "MaaWin32ControlUnit.dll").is_file()
        and (path / "resource").is_dir()
    )


def find_maa_root(refresh: bool = False) -> Path | None:
    global _cached_root
    now = time.monotonic()
    if not refresh and _cached_root is not None and now - _cached_root[0] < 30:
        return _cached_root[1]
    found = next((path for path in _candidate_roots() if _valid_root(path)), None)
    _cached_root = (now, found)
    return found


def automation_dir() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    base = Path(local) / "ArknightsAI" if local else Path.home() / ".arknights-ai"
    return base / "automation"


def _paths() -> dict[str, Path]:
    directory = automation_dir()
    return {
        "directory": directory,
        "status": directory / "maa_status.json",
        "config": directory / "maa_worker.json",
        "stop": directory / "maa_stop.flag",
        "user": directory / "maa_user",
    }


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_bool, ctypes.c_uint32]
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            exit_code = ctypes.c_uint32()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return False
            return exit_code.value == 259
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def maa_status(root: Path | None = None) -> dict[str, Any]:
    detected = root or find_maa_root()
    paths = _paths()
    saved = _read_json(paths["status"])
    pid = int(saved.get("pid") or 0)
    alive = _pid_alive(pid) if pid else False
    state = str(saved.get("state") or ("idle" if detected else "unavailable"))
    if saved and not alive and state in RUNNING_STATES:
        state = "stale"
    return {
        "available": detected is not None,
        "root": str(detected) if detected else "",
        "running": alive and state in RUNNING_STATES,
        "state": state,
        "pid": pid if alive else 0,
        "task_id": saved.get("task_id"),
        "started_at": saved.get("started_at"),
        "updated_at": saved.get("updated_at"),
        "finished_at": saved.get("finished_at"),
        "message": saved.get("message", ""),
        "task": saved.get("task", {}),
        "stop_requested": paths["stop"].exists(),
    }


def build_roguelike_task(settings: dict[str, Any]) -> dict[str, Any]:
    theme = str(settings.get("theme") or "Phantom").strip()
    if theme not in THEMES:
        raise ValueError("不支持的集成战略主题")
    mode = int(settings.get("mode", 0))
    if mode not in (0, 1, 4, 6, 7):
        raise ValueError("不支持的肉鸽模式")
    squad = str(settings.get("squad") or "后勤分队").strip()
    roles = str(settings.get("roles") or "稳扎稳打").strip()
    core_char = str(settings.get("core_char") or "").strip()
    if not squad or not roles or len(squad) > 32 or len(roles) > 32 or len(core_char) > 64:
        raise ValueError("肉鸽任务参数无效")
    starts_count = int(settings.get("starts_count", 1))
    difficulty = int(settings.get("difficulty", 0))
    if not 1 <= starts_count <= 1000 or difficulty < 0:
        raise ValueError("探索次数或难度无效")
    return {
        "theme": theme,
        "mode": mode,
        "squad": squad,
        "roles": roles,
        "core_char": core_char,
        "use_support": bool(settings.get("use_support") is True),
        "use_nonfriend_support": False,
        "starts_count": starts_count,
        "difficulty": difficulty,
        "stop_at_final_boss": False,
        "stop_at_max_level": False,
        "investment_enabled": False,
        "stop_when_investment_full": False,
        "investment_with_more_score": False,
    }


def start_maa_worker(settings: dict[str, Any], executable: str | None = None) -> dict[str, Any]:
    if os.name != "nt":
        raise ValueError("maa_requires_windows")
    if not automation._is_elevated():
        raise ValueError("elevation_required")
    root = find_maa_root(refresh=True)
    if root is None:
        raise ValueError("maa_not_found")
    current = maa_status(root)
    if current["running"]:
        raise ValueError("maa_already_running")
    game = automation._find_game_window()
    game_executable = automation.find_game_executable()
    if game is None and game_executable is None:
        raise ValueError("game_window_not_found")
    paths = _paths()
    paths["directory"].mkdir(parents=True, exist_ok=True)
    paths["stop"].unlink(missing_ok=True)
    task = build_roguelike_task(settings)
    config = {
        "root": str(root),
        "hwnd": game["handle"] if game is not None else 0,
        "game_exe": str(game_executable) if game_executable is not None else "",
        "task": task,
        "status_path": str(paths["status"]),
        "stop_path": str(paths["stop"]),
        "user_dir": str(paths["user"]),
    }
    _write_json(paths["config"], config)
    environment = os.environ.copy()
    environment["PYTHONUTF8"] = "1"
    environment["PYTHONIOENCODING"] = "utf-8"
    source_root = Path(__file__).resolve().parents[2] / "src"
    if source_root.is_dir():
        previous = environment.get("PYTHONPATH", "")
        environment["PYTHONPATH"] = str(source_root) + (os.pathsep + previous if previous else "")
    program = executable or sys.executable
    if getattr(sys, "frozen", False):
        command = [program, WORKER_FLAG, str(paths["config"])]
    else:
        command = [program, "-m", "arknights_ai.maa_backend", "--worker", str(paths["config"])]
    creation_flags = 0x08000000 | 0x00000200
    process = subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=environment,
        creationflags=creation_flags,
        close_fds=True,
    )
    _write_json(
        paths["status"],
        {
            "state": "starting",
            "pid": process.pid,
            "started_at": time.time(),
            "updated_at": time.time(),
            "message": "正在加载 MAA 资源并连接游戏窗口",
            "task": task,
        },
    )
    return maa_status(root)


def stop_maa_worker() -> dict[str, Any]:
    paths = _paths()
    current = maa_status()
    if current["running"]:
        paths["directory"].mkdir(parents=True, exist_ok=True)
        _write_json(paths["stop"], {"requested_at": time.time()})
    return {**current, "stop_requested": paths["stop"].exists()}


def _configure_library(library: ctypes.CDLL) -> None:
    library.AsstSetUserDir.argtypes = [ctypes.c_char_p]
    library.AsstSetUserDir.restype = ctypes.c_bool
    library.AsstLoadResource.argtypes = [ctypes.c_char_p]
    library.AsstLoadResource.restype = ctypes.c_bool
    library.AsstCreate.restype = ctypes.c_void_p
    library.AsstDestroy.argtypes = [ctypes.c_void_p]
    library.AsstAttachWindow.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_uint64,
        ctypes.c_uint64,
        ctypes.c_uint64,
    ]
    library.AsstAttachWindow.restype = ctypes.c_bool
    library.AsstAppendTask.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]
    library.AsstAppendTask.restype = ctypes.c_int
    library.AsstStart.argtypes = [ctypes.c_void_p]
    library.AsstStart.restype = ctypes.c_bool
    library.AsstStop.argtypes = [ctypes.c_void_p]
    library.AsstStop.restype = ctypes.c_bool
    library.AsstRunning.argtypes = [ctypes.c_void_p]
    library.AsstRunning.restype = ctypes.c_bool


class _StopRequested(Exception):
    pass


def _wait_for_game_window(
    config: dict[str, Any],
    state: dict[str, Any],
    status_path: Path,
    stop_path: Path,
) -> int:
    if stop_path.exists():
        raise _StopRequested
    game = automation._find_game_window()
    if game is not None:
        return int(game["handle"])
    game_executable = str(config.get("game_exe") or "").strip()
    if not game_executable or not Path(game_executable).is_file():
        raise ValueError("game_window_not_found")
    if not automation._is_elevated():
        raise ValueError("elevation_required")
    state.update(message="未找到游戏窗口，正在启动《明日方舟》", updated_at=time.time())
    _write_json(status_path, state)
    executable = Path(game_executable)
    process = subprocess.Popen(
        [str(executable)],
        cwd=str(executable.parent),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=0x00000200,
        close_fds=True,
    )
    deadline = time.time() + 180
    heartbeat = time.time()
    while time.time() < deadline:
        if stop_path.exists():
            raise _StopRequested
        game = automation._find_game_window()
        if game is not None:
            return int(game["handle"])
        returncode = process.poll()
        if returncode is not None and returncode != 0:
            raise RuntimeError(f"game_launch_failed:{returncode}")
        now = time.time()
        if now - heartbeat >= 2:
            state.update(
                message="等待《明日方舟》窗口出现",
                updated_at=now,
            )
            _write_json(status_path, state)
            heartbeat = now
        time.sleep(0.5)
    raise TimeoutError("game_start_timeout")


def run_worker(config_path: Path) -> int:
    config = _read_json(config_path)
    status_path = Path(config["status_path"])
    stop_path = Path(config["stop_path"])
    state: dict[str, Any] = {
        "state": "starting",
        "pid": os.getpid(),
        "started_at": time.time(),
        "updated_at": time.time(),
        "message": "正在加载 MAA",
        "task": config.get("task", {}),
    }
    _write_json(status_path, state)
    handle = None
    library = None
    dll_directory = None
    stopped_by_request = False
    try:
        root = Path(config["root"])
        if not _valid_root(root):
            raise ValueError("maa_resource_missing")
        os.environ["PATH"] = str(root) + os.pathsep + os.environ.get("PATH", "")
        os.chdir(root)
        dll_directory = os.add_dll_directory(str(root))
        library = ctypes.CDLL(str(root / "MaaCore.dll"))
        _configure_library(library)
        user_dir = Path(config["user_dir"])
        user_dir.mkdir(parents=True, exist_ok=True)
        if not library.AsstSetUserDir(str(user_dir).encode("utf-8")):
            raise RuntimeError("maa_user_dir_failed")
        if not library.AsstLoadResource(str(root).encode("utf-8")):
            raise RuntimeError("maa_resource_load_failed")
        state.update(message="正在连接游戏窗口", updated_at=time.time())
        _write_json(status_path, state)
        game_handle = _wait_for_game_window(config, state, status_path, stop_path)
        handle = library.AsstCreate()
        if not handle:
            raise RuntimeError("maa_create_failed")
        attached = library.AsstAttachWindow(
            handle,
            ctypes.c_void_p(game_handle),
            SCREENCAP_FRAME_POOL,
            MOUSE_POST_MESSAGE_WITH_CURSOR,
            KEYBOARD_SEND_MESSAGE,
        )
        if not attached:
            raise RuntimeError("maa_attach_failed")
        task = config["task"]
        task_id = library.AsstAppendTask(
            handle,
            b"Roguelike",
            json.dumps(task, ensure_ascii=False).encode("utf-8"),
        )
        if task_id == 0:
            raise RuntimeError("maa_append_task_failed")
        if not library.AsstStart(handle):
            raise RuntimeError("maa_start_failed")
        state.update(
            state="running",
            message="全自动肉鸽运行中",
            task_id=task_id,
            updated_at=time.time(),
        )
        _write_json(status_path, state)
        heartbeat = time.time()
        stop_deadline: float | None = None
        while library.AsstRunning(handle):
            now = time.time()
            if stop_path.exists() and state["state"] != "stopping":
                stopped_by_request = True
                library.AsstStop(handle)
                state.update(state="stopping", message="正在停止全自动任务")
                stop_deadline = time.time() + 10
                _write_json(status_path, state)
            if stop_deadline is not None and now >= stop_deadline:
                break
            if now - heartbeat >= 1:
                state["updated_at"] = now
                _write_json(status_path, state)
                heartbeat = now
            time.sleep(0.25)
        state.update(
            state="stopped" if stopped_by_request else "finished",
            message="已停止全自动任务" if stopped_by_request else "全自动任务已结束",
            updated_at=time.time(),
            finished_at=time.time(),
        )
        _write_json(status_path, state)
        return 0
    except _StopRequested:
        state.update(
            state="stopped",
            message="已停止全自动任务",
            updated_at=time.time(),
            finished_at=time.time(),
        )
        _write_json(status_path, state)
        return 0
    except Exception as exc:
        state.update(
            state="error",
            message=f"{type(exc).__name__}: {exc}",
            updated_at=time.time(),
            finished_at=time.time(),
        )
        _write_json(status_path, state)
        return 1
    finally:
        if library is not None and handle:
            try:
                library.AsstDestroy(handle)
            except Exception:
                pass
        stop_path.unlink(missing_ok=True)
        if dll_directory is not None:
            dll_directory.close()


def worker_main(config_path: str) -> int:
    return run_worker(Path(config_path))


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--worker":
        raise SystemExit(worker_main(sys.argv[2]))
    raise SystemExit("usage: python -m arknights_ai.maa_backend --worker CONFIG")
